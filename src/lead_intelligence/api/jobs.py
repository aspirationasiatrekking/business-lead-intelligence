import os
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.lead_intelligence.api.auth import require_user
from src.lead_intelligence.api.dependencies import get_session
from src.lead_intelligence.api.job_schemas import (
    BatchCityJobItem,
    BatchCityJobResponse,
    BatchCitySearchInput,
    BatchJobItem,
    BatchJobResponse,
    BatchSearchInput,
    DirectoryInput,
    DirectoryJobInput,
    ErrorResponse,
    JobInput,
    JobPage,
    JobProgress,
    JobResponse,
    JobStatus,
    SearchCheckResponse,
    SearchInput,
)
from src.lead_intelligence.auth.service import Principal
from src.lead_intelligence.database.exceptions import (
    PersistenceConflictError,
    RecordNotFoundError,
)
from src.lead_intelligence.database.models import (
    ProcessingFailureRecord,
    SearchJobRecord,
    SearchQueryRecord,
    SearchResultRecord,
)
from src.lead_intelligence.database.repositories.directory import DirectoryRepository
from src.lead_intelligence.database.repositories.search import (
    ACTIVE,
    SearchRepository,
    signature_conditions,
)
from src.lead_intelligence.models.directory_diagnostics import (
    public_directory_diagnostics,
)
from src.lead_intelligence.models.directory_request import generic_directory_enabled
from src.lead_intelligence.utils.country_utils import get_country_name

router = APIRouter(
    prefix="/api/v1",
    tags=["Search jobs"],
    responses={
        422: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
SessionDep = Annotated[Session, Depends(get_session)]


def job_response(
    job: SearchJobRecord,
    query: SearchQueryRecord,
    result_count: int = 0,
    failure_count: int = 0,
    *,
    show_credits: bool = False,
) -> JobResponse:
    progress = None
    live = (
        (job.search_metrics or {}).get("live_progress")
        if job.status == "running"
        else None
    )
    if isinstance(live, dict):
        try:
            progress = JobProgress.model_validate(live)
            if progress.total is not None and progress.processed > progress.total:
                progress = None
        except ValidationError:
            pass
    return JobResponse(
        id=job.id,
        query_id=query.id,
        discovery_type=query.discovery_type or "business_search",
        directory_url=query.directory_url,
        country_code=query.country_code,
        city=query.city,
        query=query.query,
        max_results=job.max_results,
        status=job.status,
        created_at=job.created_at,
        started_at=job.started_at,
        completed_at=job.completed_at,
        duration_seconds=job.duration_seconds,
        reported_credits=(
            live.get("reported_credits")
            if progress is not None
            else job.reported_credits
        )
        if show_credits
        else None,
        unknown_credit_responses=(
            (
                live.get("unknown_credit_responses")
                if progress is not None
                else job.unknown_credit_responses
            )
            if show_credits
            else None
        ),
        result_count=result_count,
        failure_count=failure_count,
        progress=progress,
        directory_diagnostics=(
            public_directory_diagnostics(job.search_metrics, job.warnings, job.status)
            if query.discovery_type == "website_directory"
            else None
        ),
    )


def job_statement():
    result_count = (
        select(func.count(SearchResultRecord.id))
        .where(SearchResultRecord.job_id == SearchJobRecord.id)
        .correlate(SearchJobRecord)
        .scalar_subquery()
    )
    failure_count = (
        select(func.count(ProcessingFailureRecord.id))
        .where(ProcessingFailureRecord.job_id == SearchJobRecord.id)
        .correlate(SearchJobRecord)
        .scalar_subquery()
    )
    return select(SearchJobRecord, SearchQueryRecord, result_count, failure_count).join(
        SearchQueryRecord, SearchJobRecord.query_id == SearchQueryRecord.id
    )


def newest_first(statement):
    return statement.order_by(
        SearchJobRecord.created_at.desc(), SearchJobRecord.id.desc()
    )


@router.post("/searches/check")
def check_search(
    body: SearchInput,
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_user)],
) -> SearchCheckResponse:
    request = body.to_domain()
    # An active job takes priority over history, even if timestamps tie.
    statement = job_statement().where(*signature_conditions(request))
    statement = newest_first(
        statement.order_by(SearchJobRecord.status.in_(ACTIVE).desc())
    ).limit(1)
    row = session.execute(statement).first()
    latest = (
        job_response(*row, show_credits=principal.role == "admin")
        if row is not None
        else None
    )
    active = latest is not None and latest.status in ACTIVE
    return SearchCheckResponse(
        exists=latest is not None,
        active_job=active,
        refetch_allowed=latest is not None and not active,
        latest_job=latest,
    )


@router.post("/jobs", status_code=202, responses={409: {"model": ErrorResponse}})
def submit_job(
    body: JobInput,
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_user)],
) -> JobResponse:
    request = body.to_domain()
    # Commit before reporting acceptance; no network activity occurs here.
    with session.begin():
        job = SearchRepository(session).submit(request, refetch=body.refetch)
        job.created_by = principal.id
        parent = session.get(SearchQueryRecord, job.query_id)
        if parent is None:
            raise RecordNotFoundError("Search query not found.")
        response = job_response(job, parent, show_credits=principal.role == "admin")
    return response


@router.post("/jobs/batch", status_code=202)
def submit_batch_jobs(
    body: BatchSearchInput,
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_user)],
) -> BatchJobResponse:
    requests = body.to_domains()
    items = []
    with session.begin():
        repository = SearchRepository(session)
        for request in requests:
            country_name = get_country_name(request.country_code)
            try:
                job = repository.submit(request)
            except PersistenceConflictError:
                items.append(
                    BatchJobItem(
                        country_code=request.country_code,
                        country_name=country_name,
                        outcome="skipped",
                        message=(
                            "An active or previous matching search was left unchanged."
                        ),
                    )
                )
                continue

            job.created_by = principal.id
            parent = session.get(SearchQueryRecord, job.query_id)
            if parent is None:
                raise RecordNotFoundError("Search query not found.")
            items.append(
                BatchJobItem(
                    country_code=request.country_code,
                    country_name=country_name,
                    outcome="queued",
                    job=job_response(
                        job,
                        parent,
                        show_credits=principal.role == "admin",
                    ),
                )
            )
    return BatchJobResponse(items=items)


@router.post("/jobs/batch-cities", status_code=202)
def submit_batch_city_jobs(
    body: BatchCitySearchInput,
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_user)],
) -> BatchCityJobResponse:
    requests = body.to_domains()
    items = []
    with session.begin():
        repository = SearchRepository(session)
        for request in requests:
            try:
                job = repository.submit(request)
            except PersistenceConflictError:
                items.append(
                    BatchCityJobItem(
                        city=request.city,
                        outcome="skipped",
                        message=(
                            "An active or previous matching search was left unchanged."
                        ),
                    )
                )
                continue
            job.created_by = principal.id
            parent = session.get(SearchQueryRecord, job.query_id)
            if parent is None:
                raise RecordNotFoundError("Search query not found.")
            items.append(
                BatchCityJobItem(
                    city=request.city,
                    outcome="queued",
                    job=job_response(
                        job, parent, show_credits=principal.role == "admin"
                    ),
                )
            )
    return BatchCityJobResponse(items=items)


def directory_enabled() -> bool:
    return os.environ.get("BLI_DIRECTORY_ENABLED") == "1"


def require_directory_enabled() -> None:
    if not directory_enabled():
        raise HTTPException(503, "Directory extraction is disabled")


@router.get("/directories/capability")
def directory_capability() -> dict[str, bool]:
    result = {"enabled": directory_enabled()}
    if generic_directory_enabled():
        result["generic"] = True
    return result


@router.post("/directories/check", dependencies=[Depends(require_directory_enabled)])
def check_directory(
    body: DirectoryInput,
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_user)],
) -> SearchCheckResponse:
    request = body.to_domain()
    statement = job_statement().where(
        SearchQueryRecord.discovery_type == "website_directory",
        SearchQueryRecord.directory_url == request.directory_url,
    )
    statement = newest_first(
        statement.order_by(SearchJobRecord.status.in_(ACTIVE).desc())
    ).limit(1)
    row = session.execute(statement).first()
    latest = job_response(*row, show_credits=principal.role == "admin") if row else None
    active = latest is not None and latest.status in ACTIVE
    return SearchCheckResponse(
        exists=latest is not None,
        active_job=active,
        refetch_allowed=latest is not None and not active,
        latest_job=latest,
    )


@router.post(
    "/directories/jobs",
    status_code=202,
    dependencies=[Depends(require_directory_enabled)],
)
def submit_directory(
    body: DirectoryJobInput,
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_user)],
) -> JobResponse:
    request = body.to_domain()
    with session.begin():
        job = DirectoryRepository(session).submit(request, refetch=body.refetch)
        job.created_by = principal.id
        parent = session.get(SearchQueryRecord, job.query_id)
        if parent is None:
            raise RecordNotFoundError("Directory query not found.")
        response = job_response(job, parent, show_credits=principal.role == "admin")
    return response


@router.get("/jobs")
def list_jobs(
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_user)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
    status: JobStatus | None = None,
    discovery_type: Literal["business_search", "website_directory"] | None = None,
) -> JobPage:
    statement = job_statement()
    if status is not None:
        statement = statement.where(SearchJobRecord.status == status)
    if discovery_type is not None:
        statement = statement.where(SearchQueryRecord.discovery_type == discovery_type)
    statement = newest_first(statement).offset(offset).limit(limit + 1)
    rows = session.execute(statement).all()
    return JobPage(
        items=[
            job_response(*row, show_credits=principal.role == "admin")
            for row in rows[:limit]
        ],
        limit=limit,
        offset=offset,
        has_more=len(rows) > limit,
    )


@router.get("/jobs/{job_id}", responses={404: {"model": ErrorResponse}})
def get_job(
    job_id: UUID,
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_user)],
) -> JobResponse:
    statement = job_statement().where(SearchJobRecord.id == job_id)
    row = session.execute(statement).one_or_none()
    if row is None:
        raise RecordNotFoundError("Search job not found.")
    return job_response(*row, show_credits=principal.role == "admin")
