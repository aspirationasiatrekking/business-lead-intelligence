from datetime import UTC, datetime
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from src.lead_intelligence.api.app import create_app
from src.lead_intelligence.api.auth import require_user
from src.lead_intelligence.api.dependencies import get_session
from src.lead_intelligence.auth.service import Principal
from src.lead_intelligence.database.exceptions import PersistenceConflictError
from src.lead_intelligence.database.models import SearchJobRecord, SearchQueryRecord

PAYLOAD = {"country_code": "np", "city": " Kathmandu ", "query": "Travel agencies"}


@pytest.fixture
def session():
    return MagicMock(spec=Session)


@pytest.fixture
def client(session):
    app = create_app(engine_factory=lambda: MagicMock(spec=Engine))
    app.dependency_overrides[get_session] = lambda: session
    principal = Principal(uuid4(), "employee", "Employee", "employee", False)
    app.dependency_overrides[require_user] = lambda: principal
    with TestClient(app) as client:
        yield client


@pytest.fixture
def row():
    query = SearchQueryRecord(
        id=uuid4(), country_code="NP", city="Kathmandu", query="Travel agencies"
    )
    job = SearchJobRecord(
        id=uuid4(),
        query_id=query.id,
        max_results=10,
        status="completed",
        created_at=datetime(2026, 11, 27, tzinfo=UTC),
        reported_credits=2,
        unknown_credit_responses=0,
    )
    return job, query, 3, 1


def test_check_no_history(client, session):
    session.execute.return_value.first.return_value = None
    response = client.post("/api/v1/searches/check", json=PAYLOAD)
    assert response.status_code == 200
    assert response.json() == {
        "exists": False,
        "active_job": False,
        "refetch_allowed": False,
        "latest_job": None,
    }
    statement = session.execute.call_args.args[0]
    params = statement.compile(dialect=postgresql.dialect()).params
    assert {"NP", "kathmandu", "travel agencies"} <= {
        value for value in params.values() if isinstance(value, str)
    }
    session.add.assert_not_called()
    session.commit.assert_not_called()


def test_check_accepts_country_only_search(client, session):
    session.execute.return_value.first.return_value = None
    response = client.post(
        "/api/v1/searches/check",
        json={"country_code": "DE", "query": "Outbound trekking companies"},
    )
    assert response.status_code == 200
    params = (
        session.execute.call_args.args[0].compile(dialect=postgresql.dialect()).params
    )
    assert "" in params.values()


@pytest.mark.parametrize(
    "state", ["queued", "running", "completed", "partial", "failed", "cancelled"]
)
def test_check_history(client, session, row, state):
    row[0].status = state
    session.execute.return_value.first.return_value = row
    response = client.post("/api/v1/searches/check", json=PAYLOAD)
    assert response.status_code == 200
    data = response.json()
    assert data["exists"] is True
    assert data["active_job"] == (state in {"queued", "running"})
    assert data["refetch_allowed"] == (state not in {"queued", "running"})
    assert data["latest_job"]["result_count"] == 3


@pytest.mark.parametrize("refetch", [False, True])
def test_submit_commits_before_response(client, session, row, refetch):
    job, query, _, _ = row
    job.status = "queued"
    job.reported_credits = 0
    session.get.return_value = query
    with patch("src.lead_intelligence.api.jobs.SearchRepository") as repo:
        repo.return_value.submit.return_value = job
        response = client.post("/api/v1/jobs", json={**PAYLOAD, "refetch": refetch})
    assert response.status_code == 202
    assert response.json()["status"] == "queued"
    assert response.json()["result_count"] == 0
    assert job.created_by == client.app.dependency_overrides[require_user]().id
    request = repo.return_value.submit.call_args.args[0]
    assert request.signature == ("NP", "kathmandu", "travel agencies")
    assert repo.return_value.submit.call_args.kwargs == {"refetch": refetch}
    session.begin.return_value.__exit__.assert_called_once_with(None, None, None)


def test_batch_submit_queues_country_only_jobs(client, session):
    principal = client.app.dependency_overrides[require_user]()
    now = datetime(2026, 12, 28, tzinfo=UTC)
    queries = [
        SearchQueryRecord(
            id=uuid4(),
            country_code=code,
            city="",
            city_normalized="",
            query="Outbound trekking companies",
            query_normalized="outbound trekking companies",
        )
        for code in ("AM", "AT")
    ]
    jobs = [
        SearchJobRecord(
            id=uuid4(),
            query_id=query.id,
            max_results=10,
            status="queued",
            created_at=now,
            reported_credits=0,
            unknown_credit_responses=0,
        )
        for query in queries
    ]
    session.get.side_effect = queries
    with patch("src.lead_intelligence.api.jobs.SearchRepository") as repository:
        repository.return_value.submit.side_effect = jobs
        response = client.post(
            "/api/v1/jobs/batch",
            json={
                "country_codes": ["AM", "AT"],
                "query": "Outbound trekking companies",
                "max_results": 10,
            },
        )

    assert response.status_code == 202
    body = response.json()
    assert [item["outcome"] for item in body["items"]] == ["queued", "queued"]
    assert [item["country_code"] for item in body["items"]] == ["AM", "AT"]
    assert all(item["job"]["city"] == "" for item in body["items"])
    assert all(job.created_by == principal.id for job in jobs)
    assert [
        call.args[0].signature for call in repository.return_value.submit.call_args_list
    ] == [
        ("AM", "", "outbound trekking companies"),
        ("AT", "", "outbound trekking companies"),
    ]
    session.begin.return_value.__exit__.assert_called_once_with(None, None, None)


def test_batch_conflict_skips_country_without_aborting_later_jobs(client, session):
    now = datetime(2026, 12, 28, tzinfo=UTC)
    query = SearchQueryRecord(
        id=uuid4(),
        country_code="AT",
        city="",
        city_normalized="",
        query="Outbound trekking companies",
        query_normalized="outbound trekking companies",
    )
    job = SearchJobRecord(
        id=uuid4(),
        query_id=query.id,
        max_results=10,
        status="queued",
        created_at=now,
        reported_credits=0,
        unknown_credit_responses=0,
    )
    session.get.return_value = query
    with patch("src.lead_intelligence.api.jobs.SearchRepository") as repository:
        repository.return_value.submit.side_effect = [
            PersistenceConflictError("private conflict"),
            job,
        ]
        response = client.post(
            "/api/v1/jobs/batch",
            json={
                "country_codes": ["AM", "AT"],
                "query": "Outbound trekking companies",
            },
        )

    assert response.status_code == 202
    body = response.json()
    assert [item["outcome"] for item in body["items"]] == ["skipped", "queued"]
    assert body["items"][0]["job"] is None
    assert "private conflict" not in response.text
    assert repository.return_value.submit.call_count == 2
    assert repository.return_value.submit.call_args_list[1].args[0].max_results == 100
    session.begin.return_value.__exit__.assert_called_once_with(None, None, None)


@pytest.mark.parametrize(
    "payload",
    [
        {"country_codes": []},
        {"country_codes": ["AM", "am"]},
        {"country_codes": ["ZZ"]},
        {"country_codes": ["AM"], "max_results": 101},
        {"country_codes": ["AM"], "query": "x" * 251},
    ],
)
def test_invalid_batch_request_does_not_open_transaction(client, session, payload):
    response = client.post(
        "/api/v1/jobs/batch",
        json={"query": "Outbound trekking companies", **payload},
    )

    assert response.status_code == 422
    session.begin.assert_not_called()


def test_conflict_rolls_back(client, session):
    with patch("src.lead_intelligence.api.jobs.SearchRepository") as repo:
        repo.return_value.submit.side_effect = PersistenceConflictError("private")
        response = client.post("/api/v1/jobs", json=PAYLOAD)
    assert response.status_code == 409
    assert response.json()["code"] == "search_conflict"
    assert "private" not in response.text
    exit_args = session.begin.return_value.__exit__.call_args.args
    assert exit_args[0] is PersistenceConflictError


@pytest.mark.parametrize(
    "overrides",
    [
        {"country_code": "ZZ"},
        {"query": "a\nprivate"},
        {"max_results": True},
        {"max_results": 101},
        {"max_results": "10"},
        {"refetch": "true"},
        {"unexpected": "private"},
        {"city": "a" * 101},
    ],
)
def test_invalid_submission(client, session, overrides):
    response = client.post("/api/v1/jobs", json={**PAYLOAD, **overrides})
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"
    assert "private" not in response.text
    session.begin.assert_not_called()


def test_history_pagination(client, session, row):
    session.execute.return_value.all.return_value = [row, row]
    response = client.get("/api/v1/jobs?limit=1&offset=2&status=completed")
    assert response.status_code == 200
    data = response.json()
    assert len(data["items"]) == 1
    assert data["has_more"] is True
    assert data["offset"] == 2
    sql = str(session.execute.call_args.args[0].compile(dialect=postgresql.dialect()))
    assert "ORDER BY" in sql and "LIMIT" in sql and "OFFSET" in sql


@pytest.mark.parametrize(
    "query", ["limit=0", "limit=101", "offset=-1", "status=unknown"]
)
def test_history_validation(client, session, query):
    response = client.get(f"/api/v1/jobs?{query}")
    assert response.status_code == 422
    session.execute.assert_not_called()


def test_job_detail(client, session, row):
    session.execute.return_value.one_or_none.return_value = row
    response = client.get(f"/api/v1/jobs/{row[0].id}")
    assert response.status_code == 200
    assert response.json()["id"] == str(row[0].id)
    assert response.json()["failure_count"] == 1


def test_job_missing(client, session):
    session.execute.return_value.one_or_none.return_value = None
    assert client.get(f"/api/v1/jobs/{uuid4()}").status_code == 404


def test_job_invalid_uuid(client, session):
    assert client.get("/api/v1/jobs/not-a-uuid").status_code == 422
    session.execute.assert_not_called()


@pytest.mark.parametrize(
    "exc, status",
    [
        (OperationalError(None, None, Exception("private")), 503),
        (SQLAlchemyError("private"), 500),
    ],
)
def test_database_error(client, session, exc, status):
    session.execute.side_effect = exc
    response = client.get("/api/v1/jobs")
    assert response.status_code == status
    assert "private" not in response.text


def test_directory_feature_disabled_by_default(client, session, monkeypatch):
    monkeypatch.delenv("BLI_DIRECTORY_ENABLED", raising=False)
    assert client.get("/api/v1/directories/capability").json() == {"enabled": False}
    response = client.post(
        "/api/v1/directories/jobs",
        json={"directory_url": "https://www.cato.travel/our-members"},
    )
    assert response.status_code == 503
    session.begin.assert_not_called()


def test_directory_submit_with_attribution(client, session, row, monkeypatch):
    monkeypatch.setenv("BLI_DIRECTORY_ENABLED", "1")
    job, parent, _, _ = row
    parent.discovery_type = "website_directory"
    parent.directory_url = "https://www.cato.travel/our-members"
    parent.country_code = parent.city = parent.query = None
    job.status = "queued"
    session.get.return_value = parent
    with patch("src.lead_intelligence.api.jobs.DirectoryRepository") as repository:
        repository.return_value.submit.return_value = job
        response = client.post(
            "/api/v1/directories/jobs",
            json={"directory_url": parent.directory_url, "max_results": 10},
        )
    assert response.status_code == 202
    body = response.json()
    assert body["discovery_type"] == "website_directory"
    assert body["country_code"] is None
    assert body["reported_credits"] is None  # employees cannot view credits
    assert job.created_by == client.app.dependency_overrides[require_user]().id
    session.begin.return_value.__exit__.assert_called_once_with(None, None, None)


def test_directory_rejects_arbitrary_url(client, session, monkeypatch):
    monkeypatch.setenv("BLI_DIRECTORY_ENABLED", "1")
    response = client.post(
        "/api/v1/directories/jobs", json={"directory_url": "https://127.0.0.1/"}
    )
    assert response.status_code == 422
    session.begin.assert_not_called()


def test_batch_city_submit_queues_independent_city_jobs(client, session):
    now = datetime(2026, 12, 28, tzinfo=UTC)
    queries = [
        SearchQueryRecord(
            id=uuid4(),
            country_code="GB",
            city=city,
            city_normalized=city.lower(),
            query="Outbound trekking companies",
            query_normalized="outbound trekking companies",
        )
        for city in ("London", "Manchester")
    ]
    jobs = [
        SearchJobRecord(
            id=uuid4(),
            query_id=query.id,
            max_results=25,
            status="queued",
            created_at=now,
            reported_credits=0,
            unknown_credit_responses=0,
        )
        for query in queries
    ]
    session.get.side_effect = queries
    with patch("src.lead_intelligence.api.jobs.SearchRepository") as repository:
        repository.return_value.submit.side_effect = jobs
        response = client.post(
            "/api/v1/jobs/batch-cities",
            json={
                "country_code": "GB",
                "cities": ["London", "Manchester"],
                "query": "Outbound trekking companies",
                "max_results": 25,
            },
        )

    assert response.status_code == 202
    body = response.json()
    assert [item["city"] for item in body["items"]] == ["London", "Manchester"]
    assert [item["job"]["city"] for item in body["items"]] == ["London", "Manchester"]
    assert [
        call.args[0].signature for call in repository.return_value.submit.call_args_list
    ] == [
        ("GB", "london", "outbound trekking companies"),
        ("GB", "manchester", "outbound trekking companies"),
    ]


@pytest.mark.parametrize(
    "cities",
    [[], ["London", "london"], ["x" * 101], [""]],
)
def test_invalid_city_batch_is_rejected_before_transaction(client, session, cities):
    response = client.post(
        "/api/v1/jobs/batch-cities",
        json={
            "country_code": "GB",
            "cities": cities,
            "query": "Outbound trekking companies",
        },
    )
    assert response.status_code == 422
    session.begin.assert_not_called()
