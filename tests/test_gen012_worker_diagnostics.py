from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

from src.lead_intelligence.api.jobs import job_response
from src.lead_intelligence.database.models import SearchJobRecord, SearchQueryRecord
from src.lead_intelligence.database.services import job_runner
from src.lead_intelligence.database.services.guarded_worker import GuardedJobRunner
from src.lead_intelligence.models.directory_request import (
    CATO_DIRECTORY,
    DirectoryRequest,
)
from src.lead_intelligence.services.live_directory import DirectoryResponseError


def test_known_failure_code_reaches_failure_transaction(capsys):
    runner = GuardedJobRunner(MagicMock(), pipeline=MagicMock())
    job_id = uuid4()
    with (
        patch.object(
            runner, "_claim", return_value=DirectoryRequest(CATO_DIRECTORY, 5)
        ),
        patch.object(
            runner,
            "_run_directory",
            side_effect=DirectoryResponseError("Directory request returned HTTP 403"),
        ),
        patch.object(runner, "_fail") as fail,
    ):
        assert runner.run(job_id) == "failed"
    fail.assert_called_once_with(job_id, "directory", directory_code="access_denied")
    log = capsys.readouterr().out
    assert str(job_id) in log and "source_host=" in log and "access_denied" in log


def test_known_code_persisted_without_raw_exception():
    runner = GuardedJobRunner(MagicMock(), pipeline=MagicMock())
    job_id = uuid4()
    job = SimpleNamespace(
        status="running", search_metrics={"live_progress": {}}, warnings=[]
    )
    with patch.object(job_runner, "SearchRepository") as repository:
        repo = repository.return_value
        repo.get_job.return_value = job
        runner._fail(job_id, "directory", directory_code="access_denied")
    assert job.search_metrics == {
        "live_progress": {},
        "directory_failure_code": "access_denied",
    }
    assert job.warnings == ["Directory execution failed."]
    repo.finish.assert_called_once_with(job_id, "failed")


def test_api_projects_directory_diagnostics_without_raw_metrics():
    query = SearchQueryRecord(
        id=uuid4(),
        discovery_type="website_directory",
        directory_url=CATO_DIRECTORY,
    )
    job = SearchJobRecord(
        id=uuid4(),
        query_id=query.id,
        max_results=100,
        status="failed",
        created_at=datetime.now(UTC),
        search_metrics={"directory_failure_code": "access_denied", "secret": "private"},
        warnings=["private warning"],
    )
    response = job_response(job, query, 0, 1).model_dump(mode="json")
    assert response["directory_diagnostics"]["failure_code"] == "access_denied"
    assert "private" not in str(response)
    assert response["reported_credits"] is None
    query.discovery_type = "business_search"
    assert job_response(job, query).directory_diagnostics is None
