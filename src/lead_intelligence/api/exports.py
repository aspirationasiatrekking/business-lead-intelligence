from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import distinct, func, select
from starlette.background import BackgroundTask

from src.lead_intelligence.api.job_schemas import ErrorResponse, SearchInput
from src.lead_intelligence.api.jobs import SessionDep
from src.lead_intelligence.database.exceptions import PersistenceValidationError
from src.lead_intelligence.database.models import (
    SearchJobRecord,
    SearchQueryRecord,
    SearchResultRecord,
)
from src.lead_intelligence.database.services.all_exports import (
    ExportFilters,
    count_filtered_businesses,
    export_all_filtered,
)
from src.lead_intelligence.database.services.directory_export import (
    actual_locations_statement,
    export_filtered,
)
from src.lead_intelligence.database.services.location_export import (
    country_business_count,
    export_country,
    export_location,
)
from src.lead_intelligence.models.directory_request import approved_directory_urls

router = APIRouter(
    prefix="/api/v1",
    tags=["Exports"],
    responses={
        422: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)


class LocationResponse(BaseModel):
    country_code: str
    city: str
    business_count: int


class LocationPage(BaseModel):
    items: list[LocationResponse]
    limit: int
    offset: int
    has_more: bool


class CountryExportCount(BaseModel):
    country_code: str
    business_count: int


class AllExportCount(BaseModel):
    record_count: int


def export_filter_query(
    actual_country_code: Annotated[list[str] | None, Query()] = None,
    actual_city: Annotated[str | None, Query(max_length=512)] = None,
    requested_country_code: Annotated[list[str] | None, Query()] = None,
    lead_group_id: Annotated[list[UUID] | None, Query()] = None,
    has_email: bool | None = None,
    has_phone: bool | None = None,
    has_website: bool | None = None,
    complete_contact: bool | None = None,
    lead_score_min: Annotated[int | None, Query(ge=0, le=100)] = None,
    lead_score_max: Annotated[int | None, Query(ge=0, le=100)] = None,
    category: Annotated[str | None, Query(max_length=256)] = None,
    source_type: Annotated[list[str] | None, Query()] = None,
    discovery_type: Literal["business_search", "website_directory"] | None = None,
    directory_source: Annotated[str | None, Query(max_length=2048)] = None,
    website_status: Annotated[str | None, Query(max_length=64)] = None,
    extraction_status: Annotated[str | None, Query(max_length=32)] = None,
    verification_status: Annotated[str | None, Query(max_length=64)] = None,
    created_from: date | None = None,
    created_to: date | None = None,
) -> ExportFilters:
    if any(
        len(values or ()) > 20
        for values in (
            actual_country_code,
            requested_country_code,
            lead_group_id,
            source_type,
        )
    ):
        raise PersistenceValidationError("Too many values in an export filter.")
    return ExportFilters(
        actual_country_codes=tuple(actual_country_code or ()),
        actual_city=actual_city,
        requested_country_codes=tuple(requested_country_code or ()),
        lead_group_ids=tuple(lead_group_id or ()),
        has_email=has_email,
        has_phone=has_phone,
        has_website=has_website,
        complete_contact=complete_contact,
        lead_score_min=lead_score_min,
        lead_score_max=lead_score_max,
        category=category,
        source_types=tuple(source_type or ()),
        discovery_type=discovery_type,
        directory_source=directory_source,
        website_status=website_status,
        extraction_status=extraction_status,
        verification_status=verification_status,
        created_from=created_from,
        created_to=created_to,
    )


@router.get("/country-export-count")
def country_export_count(
    session: SessionDep,
    country_code: Annotated[str, Query(max_length=16)],
) -> CountryExportCount:
    request = SearchInput(
        country_code=country_code, city="export", query="export"
    ).to_domain()
    return CountryExportCount(
        country_code=request.country_code,
        business_count=country_business_count(session, request.country_code),
    )


@router.get("/locations")
def locations(
    session: SessionDep,
    country_code: Annotated[str | None, Query(max_length=16)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
) -> LocationPage:
    statement = (
        select(
            SearchQueryRecord.country_code,
            func.min(SearchQueryRecord.city).label("city"),
            func.count(distinct(SearchResultRecord.business_id)).label(
                "business_count"
            ),
        )
        .join(SearchJobRecord, SearchJobRecord.query_id == SearchQueryRecord.id)
        .join(SearchResultRecord, SearchResultRecord.job_id == SearchJobRecord.id)
        .where(
            SearchJobRecord.status.in_(("completed", "partial")),
            SearchQueryRecord.discovery_type == "business_search",
        )
        .group_by(SearchQueryRecord.country_code, SearchQueryRecord.city_normalized)
        .order_by(SearchQueryRecord.country_code, SearchQueryRecord.city_normalized)
    )
    if country_code is not None:
        country = (
            SearchInput(country_code=country_code, city="export", query="export")
            .to_domain()
            .country_code
        )
        statement = statement.where(SearchQueryRecord.country_code == country)
    rows = session.execute(statement.offset(offset).limit(limit + 1)).all()
    return LocationPage(
        items=[
            LocationResponse(country_code=country, city=city, business_count=count)
            for country, city, count in rows[:limit]
        ],
        limit=limit,
        offset=offset,
        has_more=len(rows) > limit,
    )


@router.get(
    "/exports",
    response_class=Response,
    responses={
        200: {
            "content": {
                "text/csv": {"schema": {"type": "string", "format": "binary"}},
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {
                    "schema": {"type": "string", "format": "binary"}
                },
            },
            "description": "Business leads download",
        }
    },
)
def download_export(
    session: SessionDep,
    country_code: Annotated[str, Query(max_length=16)],
    city: Annotated[str | None, Query(max_length=400)] = None,
    scope: Literal["country", "city"] = "city",
    file_format: Annotated[Literal["csv", "xlsx"], Query(alias="format")] = "xlsx",
) -> Response:
    if scope == "country":
        if city is not None:
            raise PersistenceValidationError(
                "City must be omitted for a country-wide export."
            )
        request = SearchInput(
            country_code=country_code, city="export", query="export"
        ).to_domain()
        country = request.country_code
    else:
        if city is None or not city.strip():
            raise PersistenceValidationError("City is required for a city export.")
        request = SearchInput(
            country_code=country_code, city=city, query="export"
        ).to_domain()
        country = request.country_code
    # Never use user-provided city text as a filesystem path or HTTP header.
    filename = f"leads-{country}.{file_format}"
    with TemporaryDirectory(prefix="bli-export-") as directory:
        path = Path(directory) / filename
        if scope == "country":
            export_country(session, country, str(path), file_format=file_format)
        else:
            export_location(
                session,
                country,
                request.city,
                str(path),
                file_format=file_format,
            )
        content = path.read_bytes()
    media_type = (
        "text/csv; charset=utf-8"
        if file_format == "csv"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


class ActualLocationResponse(BaseModel):
    country_code: str | None
    city: str | None
    business_count: int


class ActualLocationPage(BaseModel):
    items: list[ActualLocationResponse]
    has_more: bool


@router.get("/actual-locations")
def actual_locations(
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
) -> ActualLocationPage:
    rows = session.execute(
        actual_locations_statement().offset(offset).limit(limit + 1)
    ).all()
    return ActualLocationPage(
        items=[
            ActualLocationResponse(country_code=c, city=city, business_count=count)
            for c, city, count in rows[:limit]
        ],
        has_more=len(rows) > limit,
    )


@router.get("/directories")
def directory_list(session: SessionDep):
    urls = approved_directory_urls()
    statement = (
        select(
            SearchQueryRecord.directory_url,
            func.count(distinct(SearchResultRecord.business_id)),
        )
        .join(SearchJobRecord, SearchJobRecord.query_id == SearchQueryRecord.id)
        .join(SearchResultRecord, SearchResultRecord.job_id == SearchJobRecord.id)
        .where(
            SearchQueryRecord.discovery_type == "website_directory",
            SearchJobRecord.status.in_(("completed", "partial")),
        )
        .group_by(SearchQueryRecord.directory_url)
    )
    counts = dict(session.execute(statement).all())
    urls = tuple(dict.fromkeys((*urls, *sorted(url for url in counts if url))))
    return [
        {"directory_url": url, "business_count": counts.get(url, 0)} for url in urls
    ]


@router.get("/filtered-exports", response_class=Response)
def filtered_export(
    session: SessionDep,
    directory_url: Annotated[str | None, Query(max_length=2048)] = None,
    country_code: Annotated[str | None, Query(max_length=16)] = None,
    city: Annotated[str | None, Query(max_length=512)] = None,
    file_format: Annotated[Literal["csv", "xlsx"], Query(alias="format")] = "xlsx",
) -> Response:
    filename = f"leads-filtered.{file_format}"
    with TemporaryDirectory(prefix="bli-export-") as directory:
        path = Path(directory) / filename
        export_filtered(
            session,
            str(path),
            file_format=file_format,
            directory_url=directory_url,
            country_code=country_code,
            city=city,
        )
        content = path.read_bytes()
    media_type = (
        "text/csv; charset=utf-8"
        if file_format == "csv"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/exports/all/count", response_model=AllExportCount)
def all_export_count(
    session: SessionDep,
    filters: Annotated[ExportFilters, Depends(export_filter_query)],
) -> AllExportCount:
    return AllExportCount(record_count=count_filtered_businesses(session, filters))


@router.get("/exports/all")
def download_all_export(
    session: SessionDep,
    filters: Annotated[ExportFilters, Depends(export_filter_query)],
    file_format: Annotated[Literal["csv", "xlsx"], Query(alias="format")] = "xlsx",
) -> FileResponse:
    filename = f"business-leads-all.{file_format}"
    directory = TemporaryDirectory(prefix="bli-export-all-")
    path = Path(directory.name) / filename
    prepared = False
    try:
        row_count = export_all_filtered(
            session,
            str(path),
            file_format=file_format,
            filters=filters,
        )
        response = FileResponse(
            path,
            media_type=(
                "text/csv; charset=utf-8"
                if file_format == "csv"
                else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ),
            filename=filename,
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "X-Export-Row-Count": str(row_count),
            },
            background=BackgroundTask(directory.cleanup),
        )
        prepared = True
        return response
    finally:
        if not prepared:
            directory.cleanup()
