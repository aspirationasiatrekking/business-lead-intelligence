"""Expected remote failures are typed; unexpected failures remain fatal."""

from unittest.mock import MagicMock, patch
from uuid import uuid4

import httpx
import pytest

from src.lead_intelligence.database.services import guarded_worker as worker
from src.lead_intelligence.database.services.request_budget import (
    RequestBudgetExceeded,
)
from src.lead_intelligence.models.directory_request import (
    CATO_DIRECTORY,
    DirectoryRequest,
    UnapprovedDirectoryURL,
)
from src.lead_intelligence.services import live_directory as live
from src.lead_intelligence.utils.secure_transport import UnsafeDestinationError


@pytest.fixture
def generic(monkeypatch):
    monkeypatch.setenv("BLI_GENERIC_DIRECTORIES", "1")
    monkeypatch.delenv("BLI_HTML_DIRECTORIES", raising=False)
    return "https://example.org/"


def test_no_candidates_is_expected_failure(generic):
    with (
        patch.object(live, "create_secure_client"),
        patch.object(live, "discover_generic", return_value=[]),
        pytest.raises(live.DirectoryResponseError, match="No candidate"),
    ):
        live.discover_live_directory(generic)


@pytest.mark.parametrize(
    "error, message",
    [
        (httpx.ConnectError("private details"), "network request failed"),
        (live.DownloadDeadlineExceeded("private details"), "deadline exceeded"),
        (UnsafeDestinationError("private details"), "destination blocked"),
    ],
)
def test_remote_failure_is_sanitized(generic, error, message):
    with (
        patch.object(live, "_discover_html", side_effect=error),
        pytest.raises(live.DirectoryResponseError, match=message) as caught,
    ):
        live.discover_live_directory(generic)
    assert "private details" not in str(caught.value)


def test_unexpected_value_error_not_swallowed(generic):
    with (
        patch.object(live, "_discover_html", side_effect=ValueError("bug")),
        pytest.raises(ValueError, match="bug") as caught,
    ):
        live.discover_live_directory(generic)
    assert not isinstance(caught.value, live.DirectoryResponseError)


def test_polling_continues_after_expected_directory_failure(generic):
    runner = worker.GuardedJobRunner(MagicMock(), pipeline=MagicMock())
    first, second = uuid4(), uuid4()
    failed_request = DirectoryRequest(generic, 5)
    good_request = DirectoryRequest(CATO_DIRECTORY, 5)
    with (
        patch.object(worker, "exclusive_worker"),
        patch.object(worker, "check_connection"),
        patch.object(worker, "require_no_running_jobs"),
        patch.object(runner, "next_job_id", side_effect=[first, second]),
        patch.object(runner, "_claim", side_effect=[failed_request, good_request]),
        patch.object(
            runner,
            "_run_directory",
            side_effect=[live.DirectoryResponseError("No candidates"), "completed"],
        ) as run,
        patch.object(runner, "_fail") as fail,
        patch.object(worker, "sleep", side_effect=[None, KeyboardInterrupt]),
        pytest.raises(KeyboardInterrupt),
    ):
        worker.run_guarded_worker(MagicMock(), runner, MagicMock())
    fail.assert_called_once_with(first, "directory")
    assert [call.args for call in run.call_args_list] == [
        (first, failed_request),
        (second, good_request),
    ]


def test_polling_continues_after_unapproved_directory_job():
    runner = worker.GuardedJobRunner(MagicMock(), pipeline=MagicMock())
    first, second = uuid4(), uuid4()
    unsupported = UnapprovedDirectoryURL("not reviewed")
    good_request = DirectoryRequest(CATO_DIRECTORY, 5)
    with (
        patch.object(worker, "exclusive_worker"),
        patch.object(worker, "check_connection"),
        patch.object(worker, "require_no_running_jobs"),
        patch.object(runner, "next_job_id", side_effect=[first, second]),
        patch.object(runner, "_claim", side_effect=[unsupported, good_request]),
        patch.object(
            runner, "_fail_unclaimed_directory", return_value="failed"
        ) as fail,
        patch.object(runner, "_run_directory", return_value="completed") as run,
        patch.object(worker, "sleep", side_effect=[None, KeyboardInterrupt]),
        pytest.raises(KeyboardInterrupt),
    ):
        worker.run_guarded_worker(MagicMock(), runner, MagicMock())

    fail.assert_called_once_with(first, "source_not_approved")
    run.assert_called_once_with(second, good_request)


def test_polling_continues_after_terminal_job_error(generic):
    runner = worker.GuardedJobRunner(MagicMock(), pipeline=MagicMock())
    first, second = uuid4(), uuid4()
    with (
        patch.object(worker, "exclusive_worker"),
        patch.object(worker, "check_connection"),
        patch.object(worker, "require_no_running_jobs"),
        patch.object(runner, "next_job_id", side_effect=[first, second]),
        patch.object(
            runner, "run", side_effect=[RuntimeError("pipeline failed"), "completed"]
        ) as run,
        patch.object(worker, "settle_worker_job", return_value="failed") as settle,
        patch.object(worker, "sleep", side_effect=[None, KeyboardInterrupt]),
        pytest.raises(KeyboardInterrupt),
    ):
        worker.run_guarded_worker(MagicMock(), runner, MagicMock())

    settle.assert_called_once_with(runner.session_factory, first, interrupted=False)
    assert [call.args[0] for call in run.call_args_list] == [first, second]
    assert runner.connection_check is None


def test_keyboard_interrupt_settles_active_job(generic):
    runner = worker.GuardedJobRunner(MagicMock(), pipeline=MagicMock())
    job_id = uuid4()
    with (
        patch.object(worker, "exclusive_worker"),
        patch.object(worker, "check_connection"),
        patch.object(worker, "require_no_running_jobs"),
        patch.object(runner, "next_job_id", return_value=job_id),
        patch.object(runner, "run", side_effect=KeyboardInterrupt),
        patch.object(worker, "settle_worker_job", return_value="failed") as settle,
        pytest.raises(KeyboardInterrupt),
    ):
        worker.run_guarded_worker(MagicMock(), runner, MagicMock())

    settle.assert_called_once_with(runner.session_factory, job_id, interrupted=True)
    assert runner.connection_check is None


def test_request_budget_exhaustion_stops_polling(generic):
    runner = worker.GuardedJobRunner(MagicMock(), pipeline=MagicMock())
    job_id = uuid4()
    with (
        patch.object(worker, "exclusive_worker"),
        patch.object(worker, "check_connection"),
        patch.object(worker, "require_no_running_jobs"),
        patch.object(runner, "next_job_id", return_value=job_id),
        patch.object(runner, "run", side_effect=RequestBudgetExceeded),
        patch.object(worker, "settle_worker_job") as settle,
        pytest.raises(RequestBudgetExceeded),
    ):
        worker.run_guarded_worker(MagicMock(), runner, MagicMock())

    settle.assert_not_called()
    assert runner.connection_check is None


def test_polling_stops_when_error_leaves_job_queued(generic):
    runner = worker.GuardedJobRunner(MagicMock(), pipeline=MagicMock())
    job_id = uuid4()
    with (
        patch.object(worker, "exclusive_worker"),
        patch.object(worker, "check_connection"),
        patch.object(worker, "require_no_running_jobs"),
        patch.object(runner, "next_job_id", return_value=job_id),
        patch.object(runner, "run", side_effect=RuntimeError("claim failed")),
        patch.object(worker, "settle_worker_job", return_value="queued"),
        pytest.raises(RuntimeError, match="claim failed"),
    ):
        worker.run_guarded_worker(MagicMock(), runner, MagicMock())

    assert runner.connection_check is None


def test_settle_worker_job_marks_running_job_failed(generic):
    factory = MagicMock()
    session = factory.begin.return_value.__enter__.return_value
    job_id = uuid4()
    job = MagicMock(status="running", warnings=[], stop_reason=None, id=job_id)
    with patch.object(worker, "SearchRepository") as search_repository:
        repo = search_repository.return_value
        repo.get_job.return_value = job
        repo.finish.side_effect = lambda _job_id, status: setattr(job, "status", status)

        status = worker.settle_worker_job(factory, job_id, interrupted=True)

    assert status == "failed"
    assert job.stop_reason == "interrupted"
    assert job.warnings == [
        "Operator recovered interrupted job; provider usage may be incomplete."
    ]
    repo.finish.assert_called_once_with(job_id, "failed")
    session.flush.assert_called_once()
