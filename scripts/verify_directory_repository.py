"""Rollback-only PostgreSQL checks for directory submissions in development."""

import argparse
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from src.lead_intelligence.database.engine import create_database_engine
from src.lead_intelligence.database.exceptions import PersistenceConflictError
from src.lead_intelligence.database.models import SearchJobRecord, SearchQueryRecord
from src.lead_intelligence.database.repositories.directory import DirectoryRepository
from src.lead_intelligence.database.repositories.search import SearchRepository
from src.lead_intelligence.database.settings import DatabaseSettings
from src.lead_intelligence.models.directory_request import (
    CATO_DIRECTORY,
    DirectoryRequest,
)


def expect_conflict(repository, request, *, refetch=False, message):
    try:
        repository.submit(request, refetch=refetch)
    except PersistenceConflictError as exc:
        assert message in str(exc)
    else:
        raise AssertionError("Expected directory submission conflict")


def verify(engine):
    request = DirectoryRequest(CATO_DIRECTORY, 5)
    alias = DirectoryRequest(CATO_DIRECTORY + "/", 5)
    with Session(engine) as first:
        assert first.scalar(text("SELECT current_user")) == "bli_app"
        repository = DirectoryRepository(first)
        if repository.find_query(request) is not None:
            raise RuntimeError("Existing CATO history: use a clean development DB")
        job = repository.submit(request)
        parent = repository.find_query(alias)
        assert parent.id == job.query_id
        assert parent.discovery_type == "website_directory"
        assert all(
            getattr(parent, field) is None
            for field in (
                "country_code",
                "city",
                "city_normalized",
                "query",
                "query_normalized",
            )
        )
        assert job.status == "queued" and job.max_results == 5
        assert job.reported_credits == job.unknown_credit_responses == 0
        expect_conflict(repository, alias, message="active job")
        expect_conflict(repository, alias, refetch=True, message="active job")
        print("PASS: first submission, normalization and active-job rejection")

        # The first transaction holds the unique directory signature uncommitted.
        # A separate connection must not insert another job through the repository.
        with Session(engine) as second:
            second.execute(text("SET LOCAL lock_timeout = '1500ms'"))
            try:
                DirectoryRepository(second).submit(alias, refetch=True)
            except DBAPIError as exc:
                assert getattr(exc.orig, "sqlstate", None) == "55P03"
            else:
                raise AssertionError("Concurrent submission was not blocked")
            finally:
                second.rollback()
        print("PASS: independent connection blocked by PostgreSQL lock")

        search = SearchRepository(first)
        search.start(job.id)
        search.finish(job.id, "completed")
        expect_conflict(repository, alias, message="confirm refetch")
        new_job = repository.submit(alias, refetch=True)
        assert new_job.id != job.id and new_job.query_id == job.query_id
        assert job.status == "completed" and new_job.status == "queued"
        assert (
            first.scalar(
                select(func.count())
                .select_from(SearchJobRecord)
                .where(SearchJobRecord.query_id == parent.id)
            )
            == 2
        )
        print("PASS: completed history and confirmed refetch")
        first.rollback()

    with Session(engine) as second:
        repository = DirectoryRepository(second)
        assert repository.find_query(request) is None
        job = repository.submit(alias)
        assert job.status == "queued"
        second.rollback()
    with Session(engine) as check:
        assert (
            check.scalar(
                select(func.count())
                .select_from(SearchQueryRecord)
                .where(SearchQueryRecord.directory_url == CATO_DIRECTORY)
            )
            == 0
        )
    print("PASS: rollback, lock release and independent cleanup")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--development", action="store_true", required=True)
    parser.parse_args()
    if not __debug__:
        raise RuntimeError("Run without Python optimization")
    engine = create_database_engine(DatabaseSettings.load(Path(".env")))
    try:
        verify(engine)
    finally:
        engine.dispose()
    print("ALL DIRECTORY REPOSITORY SMOKE CHECKS PASSED")


if __name__ == "__main__":
    main()
