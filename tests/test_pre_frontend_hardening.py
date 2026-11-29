from datetime import UTC, date, datetime
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
import requests
from tenacity import wait_none

from scripts.backfill_geographic_enrichment import proposed_changes
from src.lead_intelligence.api.jobs import job_response
from src.lead_intelligence.database.exceptions import PersistenceConflictError
from src.lead_intelligence.database.models import (
    BusinessRecord,
    SearchJobRecord,
    SearchQueryRecord,
)
from src.lead_intelligence.database.services.guarded_worker import (
    check_connection,
    manage_job,
    require_no_running_jobs,
)
from src.lead_intelligence.database.services.request_budget import (
    METRIC_KEY,
    RequestBudget,
    RequestBudgetExceeded,
    reserve_attempt,
)
from src.lead_intelligence.search.request_guard import (
    before_serper_request,
    guard_serper_requests,
)
from src.lead_intelligence.search.serper_provider import SerperSearchProvider
from src.lead_intelligence.services.geographic_enrichment import (
    GeographicEnrichmentService,
)

BUDGET_MODULE = "src.lead_intelligence.database.services.request_budget"
WORKER_MODULE = "src.lead_intelligence.database.services.guarded_worker"


@pytest.mark.parametrize("job,day", [(0, 100), (31, 30), (True, 100), (1, 0)])
def test_budget_rejects_invalid_limits(job, day):
    with pytest.raises(ValueError):
        RequestBudget(job, day)


def test_request_guard_is_scoped_and_restored():
    guard = MagicMock()
    before_serper_request()
    with pytest.raises(RuntimeError), guard_serper_requests(guard):
        before_serper_request()
        before_serper_request()
        raise RuntimeError("interruption")
    before_serper_request()
    assert guard.call_count == 2


def budget_session(ledger, used=0, status="running"):
    session = MagicMock()
    session.scalar.side_effect = ["read committed", date(2026, 11, 29), used]
    job = SearchJobRecord(
        id=uuid4(), status=status, search_metrics={METRIC_KEY: ledger, "other": 1}
    )
    return session, job


def test_budget_reservation_preserves_prior_days():
    session, job = budget_session({"2026-11-28": 1}, used=4)
    with patch(f"{BUDGET_MODULE}.SearchRepository") as repository:
        repository.return_value.get_job.return_value = job
        reserve_attempt(session, job.id, RequestBudget(3, 10))
    assert job.search_metrics == {
        METRIC_KEY: {"2026-11-28": 1, "2026-11-29": 1},
        "other": 1,
    }
    session.flush.assert_called_once()
    session.commit.assert_not_called()


@pytest.mark.parametrize("ledger,used", [({"2026-11-29": 3}, 3), ({}, 10)])
def test_budget_exhaustion_does_not_reserve(ledger, used):
    session, job = budget_session(ledger, used)
    with patch(f"{BUDGET_MODULE}.SearchRepository") as repository:
        repository.return_value.get_job.return_value = job
        with pytest.raises(RequestBudgetExceeded):
            reserve_attempt(session, job.id, RequestBudget(3, 10))
    session.flush.assert_not_called()


def test_invalid_ledger_fails_closed():
    session, job = budget_session({"2026-11-29": -1})
    with patch(f"{BUDGET_MODULE}.SearchRepository") as repository:
        repository.return_value.get_job.return_value = job
        with pytest.raises(RuntimeError):
            reserve_attempt(session, job.id, RequestBudget())
    session.flush.assert_not_called()


def test_budget_rejects_terminal_job():
    session, job = budget_session({}, status="completed")
    with patch(f"{BUDGET_MODULE}.SearchRepository") as repository:
        repository.return_value.get_job.return_value = job
        with pytest.raises(RuntimeError):
            reserve_attempt(session, job.id, RequestBudget())


@pytest.mark.parametrize("invalid,pid", [(True, 7), (False, 8)])
def test_worker_detects_connection_loss(invalid, pid):
    conn = MagicMock(invalidated=invalid)
    conn.scalar.return_value = pid
    with pytest.raises(RuntimeError):
        check_connection(conn, 7)


def test_running_job_blocks_new_execution():
    factory = MagicMock()
    factory.return_value.__enter__.return_value.scalar.return_value = uuid4()
    with pytest.raises(PersistenceConflictError):
        require_no_running_jobs(factory)


@pytest.mark.parametrize(
    "recover,state,expected",
    [(True, "running", "failed"), (False, "queued", "cancelled")],
)
def test_management_terminalizes_without_replay(recover, state, expected):
    factory = MagicMock()
    job = SearchJobRecord(id=uuid4(), status=state, warnings=[])
    with (
        patch(f"{WORKER_MODULE}.exclusive_worker"),
        patch(f"{WORKER_MODULE}.SearchRepository") as repository,
    ):
        repo = repository.return_value
        repo.get_job.return_value = job
        manage_job(MagicMock(), factory, job.id, recover=recover)
        repo.finish.assert_called_once_with(job.id, expected)
    if recover:
        assert job.stop_reason == "interrupted"


def test_conflicting_geography_is_not_backfilled():
    record = BusinessRecord(
        name="Test",
        address="Kathmandu, Nepal",
        country_code="US",
        geographic_sources={},
        geographic_conflicts=[],
        extraction_status="pending",
        website_status="unknown",
    )
    assert proposed_changes(record, GeographicEnrichmentService()) is None
    assert record.country is None


def test_address_backfill_does_not_mutate_record():
    record = BusinessRecord(
        name="Test",
        address="Kathmandu, Nepal",
        geographic_sources={},
        geographic_conflicts=[],
        extraction_status="pending",
        website_status="unknown",
    )
    proposal = proposed_changes(record, GeographicEnrichmentService())
    assert proposal is not None
    changes, sources = proposal
    assert changes == {"country": "Nepal", "country_code": "NP"}
    assert "country_code" in sources
    assert record.country_code is None
    assert record.geographic_sources == {}


@pytest.mark.parametrize("admin", [False, True])
def test_job_credit_visibility(admin):
    query = SearchQueryRecord(
        id=uuid4(), country_code="NP", city="Kathmandu", query="Tours"
    )
    job = SearchJobRecord(
        id=uuid4(),
        query_id=query.id,
        max_results=10,
        status="completed",
        created_at=datetime.now(UTC),
        reported_credits=7,
        unknown_credit_responses=2,
    )
    result = job_response(job, query, show_credits=admin)
    assert result.reported_credits == (7 if admin else None)
    assert result.unknown_credit_responses == (2 if admin else None)


def test_retry_reserves_each_http_attempt():
    provider = SerperSearchProvider.__new__(SerperSearchProvider)
    provider.api_key = "test-key"
    provider.settings = MagicMock(serper_timeout=1)
    provider.session = MagicMock()
    response = MagicMock(status_code=200)
    response.json.return_value = {"places": []}
    provider.session.post.side_effect = [requests.exceptions.Timeout(), response]
    guard = MagicMock()
    send = SerperSearchProvider._post.retry_with(wait=wait_none())
    with guard_serper_requests(guard):
        assert send(provider, "places", {}) == {"places": []}
    assert guard.call_count == provider.session.post.call_count == 2


def test_exhausted_budget_blocks_http_before_send():
    provider = SerperSearchProvider.__new__(SerperSearchProvider)
    provider.api_key = "test-key"
    provider.settings = MagicMock(serper_timeout=1)
    provider.session = MagicMock()
    guard = MagicMock(side_effect=RequestBudgetExceeded("limit"))
    with guard_serper_requests(guard), pytest.raises(RequestBudgetExceeded):
        provider._post("places", {})
    guard.assert_called_once()
    provider.session.post.assert_not_called()
