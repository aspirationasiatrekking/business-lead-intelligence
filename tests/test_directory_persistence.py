from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest

from src.lead_intelligence.database.exceptions import (
    PersistenceConflictError,
    PersistenceValidationError,
)
from src.lead_intelligence.database.services import directory_persistence as service
from src.lead_intelligence.models.business import Business
from src.lead_intelligence.models.directory_request import (
    CATO_DIRECTORY,
    DirectoryRequest,
)
from src.lead_intelligence.models.extraction_status import ExtractionStatus
from src.lead_intelligence.services.directory_pipeline import DirectoryExtraction


def setup_job():
    session = Mock()
    request = DirectoryRequest(CATO_DIRECTORY, 5)
    job = SimpleNamespace(
        id=uuid4(),
        query_id=uuid4(),
        max_results=5,
        status="running",
        reported_credits=0,
        unknown_credit_responses=0,
        search_metrics={},
        warnings=[],
    )
    session.get.return_value = SimpleNamespace(
        discovery_type="website_directory", directory_url=CATO_DIRECTORY
    )
    business = Business(
        name="Example Travel",
        website="https://example.org",
        source_urls=[CATO_DIRECTORY],
        extraction_status=ExtractionStatus.SUCCESS,
    )
    return session, request, job, DirectoryExtraction(1, 1, [business], [])


@pytest.mark.parametrize("ambiguous", [False, True])
def test_save_directory_job(ambiguous):
    session, request, job, result = setup_job()
    business_id = uuid4()
    with (
        patch.object(service, "SearchRepository") as repository,
        patch.object(service, "PersistentDeduplicationService") as persistence,
    ):
        repo = repository.return_value
        repo.get_job.return_value = job
        persistence.return_value.persist_many.return_value = [
            SimpleNamespace(business_id=business_id, ambiguous=ambiguous)
        ]
        status = service.save_directory_result(session, job.id, request, result)
        assert status == ("partial" if ambiguous else "completed")
        persistence.return_value.persist_many.assert_called_once_with(result.businesses)
        repo.add_results.assert_called_once_with(
            job.id, [(business_id, result.businesses[0])]
        )
        repo.finish.assert_called_once_with(job.id, status)
        assert job.search_metrics["unique_persisted"] == 1
        assert job.reported_credits == 0
        session.commit.assert_not_called()


@pytest.mark.parametrize("status", ["cancelled", "queued", "completed"])
def test_nonrunning_job_does_not_write(status):
    session, request, job, result = setup_job()
    job.status = status
    with (
        patch.object(service, "SearchRepository") as repository,
        patch.object(service, "PersistentDeduplicationService") as persistence,
    ):
        repository.return_value.get_job.return_value = job
        if status == "cancelled":
            assert (
                service.save_directory_result(session, job.id, request, result)
                == status
            )
        else:
            with pytest.raises(PersistenceConflictError):
                service.save_directory_result(session, job.id, request, result)
        persistence.assert_not_called()


def test_wrong_job_type_rejected():
    session, request, job, result = setup_job()
    session.get.return_value.discovery_type = "business_search"
    with (
        patch.object(service, "SearchRepository") as repository,
        patch.object(service, "PersistentDeduplicationService") as persistence,
    ):
        repository.return_value.get_job.return_value = job
        with pytest.raises(PersistenceValidationError):
            service.save_directory_result(session, job.id, request, result)
        persistence.assert_not_called()


def test_missing_source_rejected_before_database_access():
    session, request, job, result = setup_job()
    result.businesses[0].source_urls = []
    with pytest.raises(PersistenceValidationError):
        service.save_directory_result(session, job.id, request, result)
    session.get.assert_not_called()


def test_duplicate_ids_and_failed_extraction():
    session, request, job, result = setup_job()
    result.businesses.append(result.businesses[0])
    result.total_count = result.parsed_count = 2
    result.businesses[0].extraction_status = ExtractionStatus.FAILED
    result.processing_failures = [(0, "contact_discovery", "RuntimeError")]
    business_id = uuid4()
    with (
        patch.object(service, "SearchRepository") as repository,
        patch.object(service, "PersistentDeduplicationService") as persistence,
    ):
        repo = repository.return_value
        repo.get_job.return_value = job
        persistence.return_value.persist_many.return_value = [
            SimpleNamespace(business_id=business_id, ambiguous=False)
        ] * 2
        assert (
            service.save_directory_result(session, job.id, request, result) == "partial"
        )
        assert len(repo.add_results.call_args.args[1]) == 1
        assert repo.add_failure.call_args.args[1].stage == "contact_discovery"


def test_directory_with_provider_reservations_rejected():
    session, request, job, result = setup_job()
    job.search_metrics = {"serper_attempt_reservations": {"2026-12-01": 1}}
    with (
        patch.object(service, "SearchRepository") as repository,
        patch.object(service, "PersistentDeduplicationService") as persistence,
    ):
        repository.return_value.get_job.return_value = job
        with pytest.raises(PersistenceConflictError):
            service.save_directory_result(session, job.id, request, result)
        persistence.assert_not_called()


def test_pagination_warning_persists_partial_results():
    session, request, job, result = setup_job()
    warning = "Directory pagination stopped: a later page could not be fetched."
    result.warnings = (warning,)
    result.diagnostics = {"profiles_attempted": 3, "profiles_unavailable": 2}
    business_id = uuid4()
    with (
        patch.object(service, "SearchRepository") as repository,
        patch.object(service, "PersistentDeduplicationService") as persistence,
    ):
        repo = repository.return_value
        repo.get_job.return_value = job
        persistence.return_value.persist_many.return_value = [
            SimpleNamespace(business_id=business_id, ambiguous=False)
        ]
        status = service.save_directory_result(session, job.id, request, result)
        assert status == "partial"
        assert job.warnings == [warning]
        assert job.search_metrics["directory_diagnostics"] == result.diagnostics
        repo.add_results.assert_called_once_with(
            job.id, [(business_id, result.businesses[0])]
        )
        repo.finish.assert_called_once_with(job.id, "partial")
