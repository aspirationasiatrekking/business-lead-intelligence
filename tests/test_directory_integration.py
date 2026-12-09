from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql

from src.lead_intelligence.database.exceptions import PersistenceValidationError
from src.lead_intelligence.database.services.directory_export import (
    actual_locations_statement,
    filtered_statement,
)
from src.lead_intelligence.database.services.guarded_worker import GuardedJobRunner
from src.lead_intelligence.models.business import Business
from src.lead_intelligence.models.directory_request import (
    CATO_DIRECTORY,
    DirectoryRequest,
)
from src.lead_intelligence.search.request_guard import before_serper_request
from src.lead_intelligence.services.business_deduplication import (
    BusinessDeduplicationService,
)

MODULE = "src.lead_intelligence.database.services.guarded_worker"


def test_directory_worker_dispatch_and_guard():
    runner = GuardedJobRunner(MagicMock(), pipeline=MagicMock())
    runner.connection_check = MagicMock()
    runner.directory_workers = 3
    request = DirectoryRequest(CATO_DIRECTORY, 5)
    result = MagicMock()
    job_id = uuid4()

    def extract(*args, **kwargs):
        assert args == (CATO_DIRECTORY,)
        assert kwargs["limit"] == 5
        assert kwargs["contact_workers"] == 3
        with pytest.raises(RuntimeError, match="cannot use Serper"):
            before_serper_request()
        return result

    with (
        patch.object(runner, "_claim", return_value=request),
        patch(f"{MODULE}.extract_directory", side_effect=extract),
        patch(f"{MODULE}.save_directory_result", return_value="completed") as save,
    ):
        assert runner.run(job_id) == "completed"
    runner.pipeline.run.assert_not_called()
    save.assert_called_once_with(
        runner.session_factory.begin.return_value.__enter__.return_value,
        job_id,
        request,
        result,
    )
    assert runner.connection_check.call_count == 2


def test_directory_worker_lock_loss_prevents_save():
    runner = GuardedJobRunner(MagicMock(), pipeline=MagicMock())
    runner.connection_check = MagicMock(side_effect=[None, RuntimeError("lost lock")])
    request = DirectoryRequest(CATO_DIRECTORY, 5)
    with (
        patch(f"{MODULE}.extract_directory"),
        patch(f"{MODULE}.save_directory_result") as save,
        pytest.raises(RuntimeError, match="lost lock"),
    ):
        runner._run_directory(uuid4(), request)
    save.assert_not_called()


def test_distinct_directory_members_sharing_domain_are_not_merged():
    first = Business(
        name="First agency", website="https://example.com", source_urls=[CATO_DIRECTORY]
    )
    second = Business(name="Second agency", website="https://example.com")
    dedup = BusinessDeduplicationService()
    assert not dedup.are_duplicates(first, second)
    assert not dedup.are_duplicates(second, first)
    second.name = first.name
    assert dedup.are_duplicates(first, second)


def test_directory_and_actual_location_query_shapes():
    directory = filtered_statement(directory_url=CATO_DIRECTORY + "/").compile(
        dialect=postgresql.dialect()
    )
    assert CATO_DIRECTORY in directory.params.values()
    assert "website_directory" in directory.params.values()
    others = str(
        filtered_statement(country_code="others").compile(dialect=postgresql.dialect())
    )
    assert "businesses.country_code IS NULL" in others
    assert "businesses.id IN" in others
    locations = str(actual_locations_statement().compile(dialect=postgresql.dialect()))
    assert "CASE WHEN" in locations and "GROUP BY" in locations


@pytest.mark.parametrize(
    "filters",
    [
        {},
        {"country_code": "ZZ"},
        {"country_code": "NP", "city": "\x00"},
        {"country_code": "others", "city": "London"},
        {"directory_url": "https://127.0.0.1"},
        {"directory_url": CATO_DIRECTORY, "country_code": "AU"},
    ],
)
def test_filtered_export_rejects_invalid_filters(filters):
    with pytest.raises(PersistenceValidationError):
        filtered_statement(**filters)


def test_expected_directory_response_failure_returns_failed():
    from src.lead_intelligence.services.live_directory import DirectoryResponseError

    runner = GuardedJobRunner(MagicMock(), pipeline=MagicMock())
    request = DirectoryRequest(CATO_DIRECTORY, 5)
    job_id = uuid4()
    with (
        patch.object(runner, "_claim", return_value=request),
        patch.object(
            runner, "_run_directory", side_effect=DirectoryResponseError("Rejected")
        ),
        patch.object(runner, "_fail") as fail,
    ):
        assert runner.run(job_id) == "failed"
    fail.assert_called_once_with(job_id, "directory")


def test_unexpected_directory_failure_still_propagates():
    runner = GuardedJobRunner(MagicMock(), pipeline=MagicMock())
    request = DirectoryRequest(CATO_DIRECTORY, 5)
    job_id = uuid4()
    with (
        patch.object(runner, "_claim", return_value=request),
        patch.object(runner, "_run_directory", side_effect=RuntimeError("Lost lock")),
        patch.object(runner, "_fail") as fail,
        pytest.raises(RuntimeError, match="Lost lock"),
    ):
        runner.run(job_id)
    fail.assert_called_once_with(job_id, "directory")
