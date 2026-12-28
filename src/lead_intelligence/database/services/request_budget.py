"""Durable, conservative request-attempt reservations for cooperating workers.

A reservation is committed before sending. It is never refunded, including on
network failure. Counts are attempts, not provider-reported credits or money.
"""

import os
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from dotenv import dotenv_values
from sqlalchemy import text
from sqlalchemy.orm import Session

from src.lead_intelligence.database.repositories.search import SearchRepository

BUDGET_LOCK = 731605221
METRIC_KEY = "serper_attempt_reservations"


class RequestBudgetExceeded(RuntimeError):
    """Stop rather than risk another paid request."""


@dataclass(frozen=True, slots=True)
class RequestBudget:
    per_job: int = 300
    per_day: int = 1000

    def __post_init__(self) -> None:
        for value, upper in ((self.per_job, 1000), (self.per_day, 100000)):
            if type(value) is not int or not 1 <= value <= upper:
                raise ValueError("Invalid Serper request budget")
        if self.per_job > self.per_day:
            raise ValueError("Job budget exceeds daily budget")

    @classmethod
    def load(cls, env_file: Path) -> "RequestBudget":
        values = dotenv_values(env_file, interpolate=False)
        values.update(os.environ)

        def read(name: str, default: int) -> int:
            value = values.get(name, str(default))
            if (
                not isinstance(value, str)
                or not value.isascii()
                or not value.isdecimal()
            ):
                raise ValueError("Invalid Serper request budget")
            return int(value)

        return cls(
            per_job=read("BLI_SERPER_ATTEMPTS_PER_JOB", 300),
            per_day=read("BLI_SERPER_ATTEMPTS_PER_DAY", 1000),
        )


def reserve_attempt(session: Session, job_id: UUID, budget: RequestBudget) -> None:
    """Caller commits this short transaction before provider I/O."""
    if session.scalar(text("SHOW transaction_isolation")) != "read committed":
        raise RuntimeError("Budget requires READ COMMITTED")
    session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": BUDGET_LOCK})
    day = session.scalar(text("SELECT (clock_timestamp() AT TIME ZONE 'UTC')::date"))
    day_key = day.isoformat()
    job = SearchRepository(session).get_job(job_id, lock=True)
    if job is None or job.status != "running":
        raise RuntimeError("No active job for request reservation")
    metrics = dict(job.search_metrics or {})
    ledger = metrics.get(METRIC_KEY, {})
    if not isinstance(ledger, dict) or any(
        type(value) is not int or value < 0 for value in ledger.values()
    ):
        raise RuntimeError("Invalid stored request ledger")
    if sum(ledger.values()) >= budget.per_job:
        raise RequestBudgetExceeded("Per-job request budget exhausted")
    used = session.scalar(
        text(
            "SELECT COALESCE(SUM(CAST(search_metrics -> "
            "'serper_attempt_reservations' ->> :day AS bigint)), 0) "
            "FROM lead_intelligence.search_jobs"
        ),
        {"day": day_key},
    )
    if used >= budget.per_day:
        raise RequestBudgetExceeded("Daily request budget exhausted")
    metrics[METRIC_KEY] = {**ledger, day_key: ledger.get(day_key, 0) + 1}
    job.search_metrics = metrics
    session.flush()
