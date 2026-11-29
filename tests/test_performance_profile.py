from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from src.lead_intelligence.database.services.sql_profile import profile_sql
from src.lead_intelligence.utils.performance import (
    PerformanceProfile,
    activate,
    record_website_failure,
    timed,
)


def test_profile_isolated_and_aggregates_threads():
    profile = PerformanceProfile()

    def work():
        with activate(profile), timed("website_fetch_logical"):
            record_website_failure("HTTP_403")

    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(lambda _: work(), range(20)))
    record_website_failure("HTTP_500")
    snapshot = profile.snapshot()
    assert snapshot["counts"] == {"website_fetch_logical": 20}
    assert snapshot["website_fetch_failures"] == {"HTTP_403": 20}
    assert snapshot["seconds"]["website_fetch_logical"] >= 0


def test_measure_records_failure_and_restores_context():
    outer, inner = PerformanceProfile(), PerformanceProfile()
    with activate(outer):
        with pytest.raises(ValueError), activate(inner), timed("discovery_wall"):
            raise ValueError("not recorded")
        record_website_failure("HTTP_429")
    assert inner.snapshot()["counts"] == {"discovery_wall": 1}
    assert outer.snapshot()["website_fetch_failures"] == {"HTTP_429": 1}
    assert "not recorded" not in str(inner.snapshot())


def test_sql_profile_counts_only_scoped_statements():
    engine = create_engine("sqlite://")
    try:
        with Session(engine) as session:
            with profile_sql(session, enabled=True) as profile:
                session.execute(text("SELECT 1"))
                session.execute(text("SELECT 2"))
            session.execute(text("SELECT 3"))
            assert profile.available
            assert profile.count == 2
            assert profile.seconds >= 0
    finally:
        engine.dispose()


def test_disabled_sql_profile_does_not_connect():
    with profile_sql(None, enabled=False) as profile:
        assert not profile.available
        assert profile.count == 0
