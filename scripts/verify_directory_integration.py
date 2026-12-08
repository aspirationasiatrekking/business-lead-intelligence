"""Rollback-only development check of both discovery methods; no real network I/O."""

import argparse
import csv
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from openpyxl import load_workbook
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from scripts.directory_verification_helpers import assert_export_additions
from scripts.verify_database_pipeline import SimulatedPipeline, verify_permissions
from src.lead_intelligence.auth.security import hash_password
from src.lead_intelligence.database.engine import create_database_engine
from src.lead_intelligence.database.exceptions import PersistenceConflictError
from src.lead_intelligence.database.models import (
    BusinessRecord,
    ProcessingFailureRecord,
    SearchJobRecord,
    SearchQueryRecord,
    SearchResultRecord,
    UserRecord,
)
from src.lead_intelligence.database.repositories.directory import DirectoryRepository
from src.lead_intelligence.database.repositories.search import SearchRepository
from src.lead_intelligence.database.services.directory_export import export_filtered
from src.lead_intelligence.database.services.directory_geography_repair import (
    apply_proposal,
    proposal,
)
from src.lead_intelligence.database.services.guarded_worker import (
    GuardedJobRunner,
    run_guarded_worker,
)
from src.lead_intelligence.database.services.location_export import (
    load_location_businesses,
)
from src.lead_intelligence.database.services.request_budget import (
    METRIC_KEY,
    RequestBudget,
)
from src.lead_intelligence.database.settings import DatabaseSettings
from src.lead_intelligence.models.business import Business
from src.lead_intelligence.models.directory_request import (
    CATO_DIRECTORY,
    DirectoryRequest,
)
from src.lead_intelligence.models.extraction_status import ExtractionStatus
from src.lead_intelligence.models.pipeline_progress import PipelineProgress
from src.lead_intelligence.models.search_request import SearchRequest
from src.lead_intelligence.search.request_guard import before_serper_request
from src.lead_intelligence.services.directory_pipeline import DirectoryExtraction
from src.lead_intelligence.services.lead_scoring import LeadScoringService


class FakeSearch(SimulatedPipeline):
    def run(self, request, *, on_progress=None):
        if on_progress is not None:
            on_progress(PipelineProgress("searching"))
        return super().run(request)


def directory_history(session, directory_url=CATO_DIRECTORY):
    """Capture actual directory query/job/result rows for rollback comparison."""
    query_ids = select(SearchQueryRecord.id).where(
        SearchQueryRecord.directory_url == directory_url
    )
    job_ids = select(SearchJobRecord.id).where(SearchJobRecord.query_id.in_(query_ids))
    statements = (
        select(SearchQueryRecord.__table__)
        .where(SearchQueryRecord.id.in_(query_ids))
        .order_by(SearchQueryRecord.id),
        select(SearchJobRecord.__table__)
        .where(SearchJobRecord.id.in_(job_ids))
        .order_by(SearchJobRecord.id),
        select(SearchResultRecord.__table__)
        .where(SearchResultRecord.job_id.in_(job_ids))
        .order_by(SearchResultRecord.id),
        select(ProcessingFailureRecord.__table__)
        .where(ProcessingFailureRecord.job_id.in_(job_ids))
        .order_by(ProcessingFailureRecord.id),
    )
    return tuple(session.execute(statement).all() for statement in statements)


def directory_export_rows(session, file_format, directory_url=CATO_DIRECTORY):
    """Read a temporary export in memory, including its header."""
    with TemporaryDirectory() as folder:
        path = Path(folder) / f"leads.{file_format}"
        count = export_filtered(
            session, str(path), file_format=file_format, directory_url=directory_url
        )
        if file_format == "csv":
            with path.open(encoding="utf-8-sig", newline="") as file:
                rows = [tuple(row) for row in csv.reader(file)]
        else:
            workbook = load_workbook(path, read_only=True)
            try:
                rows = list(workbook.active.values)
            finally:
                workbook.close()
        assert len(rows) == count + 1
        return rows


def verify(engine, factory, marker, baseline_exports, directory_url=CATO_DIRECTORY):
    request = DirectoryRequest(directory_url, 2)
    search = SearchRequest("NP", f"BLI integration {marker}", "first query", 2)
    with factory.begin() as session:
        repository = DirectoryRepository(session)
        existing = repository.find_query(request)
        user = UserRecord(
            username=f"bli-{marker}",
            display_name="Synthetic integration user",
            password_hash=hash_password(uuid4().hex),
            role="employee",
            is_active=True,
            must_change_password=False,
        )
        session.add(user)
        session.flush()
        # Existing history is legitimate. The repository still rejects active jobs.
        directory = repository.submit(request, refetch=existing is not None)
        directory.created_by = user.id
        directory_id = directory.id
        search_job = SearchRepository(session).submit(search)
        search_job.created_by = user.id
        search_id = search_job.id
        owner_id = user.id
    runner = GuardedJobRunner(factory, pipeline=FakeSearch(marker))
    runner.directory_workers = 2

    def simulated_directory(url, *, limit, contact_workers, on_progress):
        assert contact_workers == 2
        assert url == directory_url and limit == 2
        try:
            before_serper_request()
        except RuntimeError as exc:
            assert "cannot use Serper" in str(exc)
        else:
            raise AssertionError("Unexpectedly permitted directory Serper request")
        on_progress(PipelineProgress("searching", reported_credits=0))
        businesses = [
            Business(
                name=f"BLI {marker} directory {index}",
                website=f"https://directory-{marker}-{index}.example.com",
                source_urls=[directory_url],
                emails=[f"contact-{marker}-{index}@example.com"],
                extraction_status=ExtractionStatus.SUCCESS,
            )
            for index in range(2)
        ]
        # A synthetic malformed address exercises controlled repair below.
        businesses[0].address = "123 Example Road, Sydney NSW 2000"
        businesses[0].city = "123 Example Road"
        businesses[0].state = "Sydney"
        businesses[0].country_code = "AU"
        businesses[0].country = "Australia"
        for business in businesses:
            LeadScoringService().evaluate_business(business)
        on_progress(PipelineProgress("completed", processed=2, total=2))
        return DirectoryExtraction(2, 2, businesses, [])

    with patch(
        "src.lead_intelligence.database.services.guarded_worker.extract_directory",
        side_effect=simulated_directory,
    ):
        run_guarded_worker(engine, runner, RequestBudget(), job_id=directory_id)
    run_guarded_worker(engine, runner, RequestBudget(), job_id=search_id)
    with factory() as session:
        directory = session.get(SearchJobRecord, directory_id)
        assert directory.status == "completed"
        assert directory.reported_credits == directory.unknown_credit_responses == 0
        assert not directory.search_metrics.get(METRIC_KEY)
        assert directory.search_metrics["unique_persisted"] == 2
        assert session.get(SearchJobRecord, search_id).status == "completed"
        assert len(load_location_businesses(session, "NP", search.city)) == 1
        expected_names = {f"BLI {marker} directory {index}" for index in range(2)}
        for file_format, before in baseline_exports.items():
            after = directory_export_rows(session, file_format, directory_url)
            assert_export_additions(before, after, expected_names)
    # Only the marker-owned test record is repaired, inside the outer rollback.
    with factory.begin() as session:
        record = session.scalars(
            select(BusinessRecord)
            .where(BusinessRecord.name == f"BLI {marker} directory 0")
            .with_for_update()
        ).one()
        report = proposal(record, directory_url)
        assert report is not None
        assert (record.city, record.state) == ("123 Example Road", "Sydney")
        original_id, score = record.id, record.lead_score
        apply_proposal(record, report, report["approval_token"])
        session.flush()
        session.refresh(record)
        assert record.id == original_id and record.lead_score == score
        assert (record.city, record.state) == ("Sydney", "New South Wales")
        assert record.country_code == "AU"
        assert proposal(record, directory_url) is None
    print("PASS: approved synthetic city/state correction (rollback only)")
    # Existing eligible-user rule is still enforced before directory network I/O.
    with factory.begin() as session:
        retry = DirectoryRepository(session).submit(request, refetch=True)
        retry.created_by = owner_id
        retry_id = retry.id
        session.get(UserRecord, owner_id).is_active = False
    try:
        run_guarded_worker(engine, runner, RequestBudget(), job_id=retry_id)
    except PersistenceConflictError:
        pass
    else:
        raise AssertionError("Inactive submitter was permitted to run")
    print("PASS: both dispatch modes, canonical directory exports, zero provider use")
    print("PASS: inactive submitter rejected")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--development", action="store_true", required=True)
    parser.add_argument("--confirm-workers-stopped", action="store_true", required=True)
    parser.add_argument("--directory-url", default=CATO_DIRECTORY)
    args = parser.parse_args()
    directory_url = DirectoryRequest(args.directory_url).directory_url
    if not __debug__:
        raise RuntimeError("Run without Python optimization")
    marker = uuid4().hex
    engine = create_database_engine(DatabaseSettings.load(Path(".env")))
    try:
        with engine.connect() as connection:
            verify_permissions(connection)
            connection.rollback()
            outer = connection.begin()
            try:
                factory = sessionmaker(
                    bind=connection,
                    autoflush=False,
                    expire_on_commit=False,
                    join_transaction_mode="create_savepoint",
                )
                with factory() as session:
                    baseline_history = directory_history(session, directory_url)
                    baseline_exports = {
                        fmt: directory_export_rows(session, fmt, directory_url)
                        for fmt in ("csv", "xlsx")
                    }
                verify(engine, factory, marker, baseline_exports, directory_url)
            finally:
                outer.rollback()
        with sessionmaker(bind=engine)() as session:
            assert directory_history(session, directory_url) == baseline_history
            for fmt, before in baseline_exports.items():
                after = directory_export_rows(session, fmt, directory_url)
                assert before[0] == after[0]
                assert Counter(before[1:]) == Counter(after[1:])
        with engine.connect() as connection:
            assert (
                connection.scalar(
                    select(func.count())
                    .select_from(SearchQueryRecord)
                    .where(SearchQueryRecord.city == f"BLI integration {marker}")
                )
                == 0
            )
            assert (
                connection.scalar(
                    select(func.count())
                    .select_from(BusinessRecord)
                    .where(BusinessRecord.name.contains(marker))
                )
                == 0
            )
            assert (
                connection.scalar(
                    select(func.count())
                    .select_from(UserRecord)
                    .where(UserRecord.username == f"bli-{marker}")
                )
                == 0
            )
        print("PASS: existing directory history and exported records unchanged")
        print("ALL DIRECTORY INTEGRATION SMOKE CHECKS PASSED (rolled back)")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
