"""Trusted-host worker CLI. Paid work requires an explicit execution mode."""

import argparse
import os
import sys
from functools import partial
from pathlib import Path
from uuid import UUID

from dotenv import dotenv_values

from src.lead_intelligence.database.engine import create_database_engine
from src.lead_intelligence.database.services.guarded_worker import (
    GuardedJobRunner,
    manage_job,
    run_guarded_worker,
)
from src.lead_intelligence.database.services.request_budget import RequestBudget
from src.lead_intelligence.database.session import create_session_factory
from src.lead_intelligence.database.settings import DatabaseSettings
from src.lead_intelligence.services.business_search import BusinessSearchService
from src.lead_intelligence.services.contact_discovery import ContactDiscoveryService
from src.lead_intelligence.services.lead_pipeline import LeadPipelineService
from src.lead_intelligence.settings import ApplicationSettings


def load_worker_directory_environment(env_file: Path) -> None:
    """Load directory admission settings from .env without overriding the shell."""
    values = dotenv_values(env_file, interpolate=False)
    for name in ("BLI_GENERIC_DIRECTORIES", "BLI_HTML_DIRECTORIES"):
        value = values.get(name)
        if name not in os.environ and isinstance(value, str):
            os.environ[name] = value


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--job-id", type=UUID, help="Execute only this queued job")
    mode.add_argument(
        "--poll", action="store_true", help="Execute eligible queued jobs"
    )
    mode.add_argument("--recover-job", type=UUID, help="Fail an interrupted job")
    mode.add_argument("--cancel-job", type=UUID, help="Cancel a queued job")
    parser.add_argument("--confirm-workers-stopped", action="store_true")
    parser.add_argument("--contact-workers", type=int, choices=range(1, 6), default=5)
    parser.add_argument("--directory-workers", type=int, choices=range(1, 6), default=1)
    args = parser.parse_args()
    if args.recover_job and not args.confirm_workers_stopped:
        parser.error("Recovery requires --confirm-workers-stopped")
    engine = None
    try:
        env_file = Path(__file__).resolve().parents[1] / ".env"
        load_worker_directory_environment(env_file)
        database = DatabaseSettings.load(env_file)
        if database.username.split(".", 1)[0] != "bli_app":
            raise RuntimeError("Invalid runtime database role.")
        if database.pool_size + database.max_overflow < 2:
            raise ValueError("Worker requires two available database connections.")
        engine = create_database_engine(database)
        factory = create_session_factory(engine)
        if args.recover_job or args.cancel_job:
            manage_job(
                engine,
                factory,
                args.recover_job or args.cancel_job,
                recover=args.recover_job is not None,
            )
            return 0
        budget = RequestBudget.load(env_file)
        settings = ApplicationSettings.load(env_file)
        if not settings.serper_api_key or settings.serper_rps != 1:
            raise ValueError("Worker requires a Serper key and a one-RPS limit.")
        pipeline = LeadPipelineService(
            search_factory=partial(BusinessSearchService, settings=settings),
            contact_service=ContactDiscoveryService(settings=settings),
            contact_workers=args.contact_workers,
        )
        runner = GuardedJobRunner(factory, pipeline=pipeline)
        runner.directory_workers = args.directory_workers
        run_guarded_worker(engine, runner, budget, job_id=args.job_id)
        return 0
    except KeyboardInterrupt:
        print(
            "Worker interrupted. If a job was running, it was marked failed; "
            "check job status before restarting.",
            file=sys.stderr,
        )
        return 130
    except Exception as exc:
        # No SQL parameters, provider responses, credentials or raw traceback.
        print(
            f"Worker stopped ({type(exc).__name__}). Check job status before retrying.",
            file=sys.stderr,
        )
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
