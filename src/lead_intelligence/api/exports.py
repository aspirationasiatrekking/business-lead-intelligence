from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel
from sqlalchemy import distinct, func, select

from src.lead_intelligence.api.job_schemas import ErrorResponse, SearchInput
from src.lead_intelligence.api.jobs import SessionDep
from src.lead_intelligence.database.exceptions import PersistenceValidationError
from src.lead_intelligence.database.models import (
    SearchJobRecord,
    SearchQueryRecord,
    SearchResultRecord,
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
        if city is None:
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
