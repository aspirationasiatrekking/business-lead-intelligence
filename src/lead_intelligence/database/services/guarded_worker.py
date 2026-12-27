"""Conservative recovery and durable request budgets for the worker CLI."""

from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from time import monotonic, sleep
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session, sessionmaker

from src.lead_intelligence.database.exceptions import PersistenceConflictError
from src.lead_intelligence.database.models import SearchJobRecord
from src.lead_intelligence.database.repositories.search import SearchRepository
from src.lead_intelligence.database.services.directory_persistence import (
    save_directory_result,
)
from src.lead_intelligence.database.services.request_budget import (
    RequestBudget,
    RequestBudgetExceeded,
    reserve_attempt,
)
from src.lead_intelligence.database.services.worker import (
    POLL_SECONDS,
    WorkerJobRunner,
    exclusive_worker,
)
from src.lead_intelligence.models.directory_request import DirectoryRequest
from src.lead_intelligence.models.pipeline_progress import PipelineProgress
from src.lead_intelligence.models.pipeline_result import PipelineResult
from src.lead_intelligence.models.search_request import SearchRequest
from src.lead_intelligence.search.request_guard import guard_serper_requests
from src.lead_intelligence.services.directory_pipeline import extract_directory


def check_connection(conn: Connection, backend_pid: int) -> None:
    if conn.invalidated or conn.scalar(text("SELECT pg_backend_pid()")) != backend_pid:
        raise RuntimeError("Worker lock connection lost")


def require_no_running_jobs(factory: sessionmaker[Session]) -> None:
    # An abandoned running job is ambiguous: do not automatically replay it.
    with factory() as session:
        running = session.scalar(
            select(SearchJobRecord.id)
            .where(SearchJobRecord.status == "running")
            .limit(1)
        )
        if running is not None:
            raise PersistenceConflictError("A running job requires operator review")


def fail_running_job(
    session: Session,
    repo: SearchRepository,
    job: SearchJobRecord,
    *,
    interrupted: bool,
) -> None:
    warning = (
        "Operator recovered interrupted job; provider usage may be incomplete."
        if interrupted
        else "Worker execution failed; provider usage may be incomplete."
    )
    job.warnings = [*(job.warnings or []), warning]
    job.stop_reason = "interrupted" if interrupted else "worker_error"
    session.flush()
    repo.finish(job.id, "failed")


def settle_worker_job(
    factory: sessionmaker[Session], job_id: UUID, *, interrupted: bool
) -> str | None:
    """Fail an active job after a worker error without replaying its requests."""
    with factory.begin() as session:
        repo = SearchRepository(session)
        job = repo.get_job(job_id, lock=True)
        if job is None:
            return None
        if job.status == "running":
            fail_running_job(session, repo, job, interrupted=interrupted)
        return job.status


def manage_job(
    engine: Engine,
    factory: sessionmaker[Session],
    job_id: UUID,
    *,
    recover: bool,
) -> None:
    """Terminalize a reviewed job without sending a request or replaying it."""
    with exclusive_worker(engine):
        with factory.begin() as session:
            repo = SearchRepository(session)
            job = repo.get_job(job_id, lock=True)
            expected = "running" if recover else "queued"
            if job is None or job.status != expected:
                raise PersistenceConflictError("Job is not in the expected state")
            if recover:
                fail_running_job(session, repo, job, interrupted=True)
            else:
                repo.finish(job_id, "cancelled")
    print(f"Job {job_id}: {'failed' if recover else 'cancelled'}", flush=True)


class GuardedJobRunner(WorkerJobRunner):
    """Check worker ownership before entering the atomic result transaction."""

    connection_check: Callable[[], None] | None = None
    directory_workers: int = 1

    def _progress_callback(
        self, job_id: UUID, *, check_every_event: bool = False
    ) -> Callable[[PipelineProgress], None]:
        last_write = float("-inf")
        last_stage = None

        def progress(event: PipelineProgress) -> None:
            nonlocal last_write, last_stage
            now = monotonic()
            if self.connection_check is None:
                raise RuntimeError("Guarded runner requires a worker connection")
            if check_every_event:
                self.connection_check()
            if event.stage == last_stage and now - last_write < 3:
                return
            if not check_every_event:
                self.connection_check()
            with self.session_factory.begin() as session:
                job = SearchRepository(session).get_job(job_id, lock=True)
                if job is None or job.status != "running":
                    raise PersistenceConflictError("Job is not running")
                snapshot = asdict(event)
                if event.stage == "completed":
                    snapshot["stage"] = "saving"
                snapshot["updated_at"] = datetime.now(UTC).isoformat()
                job.search_metrics = {
                    **(job.search_metrics or {}),
                    "live_progress": snapshot,
                }
            last_write, last_stage = now, event.stage

        return progress

    def _run_pipeline(self, job_id: UUID, request: SearchRequest) -> PipelineResult:
        return self.pipeline.run(request, on_progress=self._progress_callback(job_id))

    def _run_directory(self, job_id: UUID, request: DirectoryRequest) -> str:
        if self.connection_check is None:
            raise RuntimeError("Guarded runner requires a worker connection")
        self.connection_check()

        def deny_provider() -> None:
            raise RuntimeError("Directory jobs cannot use Serper")

        with guard_serper_requests(deny_provider):
            result = extract_directory(
                request.directory_url,
                limit=request.max_results,
                contact_workers=self.directory_workers,
                on_progress=self._progress_callback(job_id, check_every_event=True),
            )
        self.connection_check()
        with self.session_factory.begin() as session:
            return save_directory_result(session, job_id, request, result)

    def _save(
        self, job_id: UUID, request: SearchRequest, result: PipelineResult
    ) -> str:
        if self.connection_check is None:
            raise RuntimeError("Guarded runner requires a worker connection")
        self.connection_check()
        return super()._save(job_id, request, result)


def run_guarded_worker(
    engine: Engine,
    runner: GuardedJobRunner,
    budget: RequestBudget,
    *,
    job_id: UUID | None = None,
) -> None:
    factory = runner.session_factory
    with exclusive_worker(engine) as conn:
        pid = conn.scalar(text("SELECT pg_backend_pid()"))
        while True:
            check_connection(conn, pid)
            require_no_running_jobs(factory)
            selected = job_id if job_id is not None else runner.next_job_id()
            if selected is not None:

                def guard(selected: UUID = selected) -> None:
                    check_connection(conn, pid)
                    with factory.begin() as session:
                        reserve_attempt(session, selected, budget)
                    check_connection(conn, pid)

                print(f"Executing job {selected}", flush=True)
                runner.connection_check = lambda: check_connection(conn, pid)
                try:
                    try:
                        with guard_serper_requests(guard):
                            # Keep claim, save and failure transaction boundaries.
                            status = runner.run(selected)
                    except KeyboardInterrupt:
                        status = settle_worker_job(factory, selected, interrupted=True)
                        if status == "failed":
                            print(
                                f"Job {selected}: interrupted and marked failed; "
                                "provider usage may be incomplete.",
                                flush=True,
                            )
                        raise
                    except RequestBudgetExceeded:
                        raise
                    except Exception as exc:
                        status = settle_worker_job(factory, selected, interrupted=False)
                        if status not in {
                            "completed",
                            "partial",
                            "failed",
                            "cancelled",
                        }:
                            raise
                        print(
                            f"Job {selected}: {type(exc).__name__}; "
                            f"status={status}. Continuing worker.",
                            flush=True,
                        )
                finally:
                    runner.connection_check = None
                check_connection(conn, pid)
                print(f"Job {selected}: {status}", flush=True)
            if job_id is not None:
                return
            sleep(POLL_SECONDS)
