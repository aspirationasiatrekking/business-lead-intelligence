"""Persist directory observations using the existing canonical write policy."""

from uuid import UUID

from sqlalchemy.orm import Session

from src.lead_intelligence.database.exceptions import (
    PersistenceConflictError,
    PersistenceValidationError,
    RecordNotFoundError,
)
from src.lead_intelligence.database.models import SearchQueryRecord
from src.lead_intelligence.database.repositories.search import SearchRepository
from src.lead_intelligence.database.services.persistent_deduplication import (
    PersistentDeduplicationService,
)
from src.lead_intelligence.models.business import Business
from src.lead_intelligence.models.directory_request import DirectoryRequest
from src.lead_intelligence.models.extraction_status import ExtractionStatus
from src.lead_intelligence.models.processing_result import ProcessingFailure
from src.lead_intelligence.services.directory_pipeline import DirectoryExtraction


def save_directory_result(
    session: Session,
    job_id: UUID,
    request: DirectoryRequest,
    result: DirectoryExtraction,
) -> str:
    """Save a running directory job; caller must commit or roll back as a unit."""
    if not isinstance(request, DirectoryRequest) or not isinstance(
        result, DirectoryExtraction
    ):
        raise PersistenceValidationError("Directory request and result required.")
    businesses = result.businesses
    if (
        type(result.total_count) is not int
        or type(result.parsed_count) is not int
        or not 0 <= len(businesses) <= result.parsed_count == result.total_count
        or len(businesses) > request.max_results
        or any(
            not isinstance(b, Business) or request.directory_url not in b.source_urls
            for b in businesses
        )
    ):
        raise PersistenceValidationError("Invalid directory observations.")
    failures = []
    for index, stage, message in result.processing_failures:
        if type(index) is not int or not 0 <= index < len(businesses):
            raise PersistenceValidationError("Invalid directory failure index.")
        failures.append(
            ProcessingFailure(index, stage, message, businesses[index].name)
        )

    repo = SearchRepository(session)
    job = repo.get_job(job_id, lock=True)
    if job is None:
        raise RecordNotFoundError("Directory job not found.")
    query = session.get(SearchQueryRecord, job.query_id)
    if (
        query is None
        or query.discovery_type != "website_directory"
        or query.directory_url != request.directory_url
        or job.max_results != request.max_results
    ):
        raise PersistenceValidationError("Directory result does not match job.")
    if job.status == "cancelled":
        return "cancelled"
    if job.status != "running":
        raise PersistenceConflictError("Directory job is not running.")
    if (
        job.reported_credits
        or job.unknown_credit_responses
        or (job.search_metrics or {}).get("serper_attempt_reservations")
    ):
        raise PersistenceConflictError("Unexpected directory provider credits.")

    saved = PersistentDeduplicationService(session).persist_many(businesses)
    associations = []
    seen = set()
    ambiguous = 0
    for observation, record in zip(businesses, saved, strict=True):
        ambiguous += int(record.ambiguous)
        if record.business_id not in seen:
            seen.add(record.business_id)
            associations.append((record.business_id, observation))
    repo.add_results(job_id, associations)
    for failure in failures:
        repo.add_failure(job_id, failure)
    job.search_metrics = {
        **(job.search_metrics or {}),
        "total_discovered": result.total_count,
        "total_mapped": len(businesses),
        "parsed_count": result.parsed_count,
        "total_processed": len(businesses),
        "total_scored": sum(b.lead_score is not None for b in businesses),
        "unique_persisted": len(seen),
        "ambiguous_matches": ambiguous,
        "extraction_counts": result.summary()["extraction_counts"],
        "businesses_with_email": sum(bool(b.emails) for b in businesses),
        "businesses_with_phone": sum(bool(b.phone_numbers) for b in businesses),
        "businesses_with_website": sum(bool(b.website) for b in businesses),
        "businesses_with_address": sum(bool(b.address) for b in businesses),
    }
    if result.diagnostics is not None:
        job.search_metrics = {
            **job.search_metrics,
            "directory_diagnostics": result.diagnostics,
        }
    if result.warnings:
        job.warnings = [*(job.warnings or []), *result.warnings]
    if ambiguous:
        job.warnings = [
            *(job.warnings or []),
            "Ambiguous business identities kept separate.",
        ]
    partial = bool(failures or ambiguous or result.warnings) or any(
        b.extraction_status in (ExtractionStatus.FAILED, ExtractionStatus.PARTIAL)
        for b in businesses
    )
    status = "partial" if partial else "completed"
    session.flush()
    repo.finish(job_id, status)
    return status
