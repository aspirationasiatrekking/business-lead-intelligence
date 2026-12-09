"""Export canonical businesses without changing requested-location exports."""

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, selectinload

from src.lead_intelligence.database.exceptions import PersistenceValidationError
from src.lead_intelligence.database.mappers.business import complete_record_to_business
from src.lead_intelligence.database.models import (
    BusinessContactRecord,
    BusinessRecord,
    SearchJobRecord,
    SearchQueryRecord,
    SearchResultRecord,
)
from src.lead_intelligence.database.services.location_export import MAX_EXPORT_ROWS
from src.lead_intelligence.database.validation import validate_business_city
from src.lead_intelligence.exporters.csv_exporter import export_businesses_to_csv
from src.lead_intelligence.exporters.excel_exporter import export_businesses_to_excel
from src.lead_intelligence.models.directory_request import (
    CATO_DIRECTORY,
    validate_public_directory_url,
)
from src.lead_intelligence.services.contact_relevance import prioritize_website_emails
from src.lead_intelligence.utils.country_utils import validate_country_code


def eligible_ids(directory_url: str | None = None):
    statement = (
        select(SearchResultRecord.business_id)
        .join(SearchJobRecord, SearchResultRecord.job_id == SearchJobRecord.id)
        .join(SearchQueryRecord, SearchJobRecord.query_id == SearchQueryRecord.id)
        .where(SearchJobRecord.status.in_(("completed", "partial")))
    )
    if directory_url is not None:
        url = directory_url.strip()
        if url == CATO_DIRECTORY + "/":
            url = CATO_DIRECTORY
        validate_public_directory_url(url)
        statement = statement.where(
            SearchQueryRecord.discovery_type == "website_directory",
            SearchQueryRecord.directory_url == url,
        )
    return statement


def actual_locations_statement():
    # Unknown countries form one Others bucket, regardless of city text.
    city = case(
        (BusinessRecord.country_code.is_(None), None), else_=BusinessRecord.city
    )
    return (
        select(BusinessRecord.country_code, city.label("city"), func.count())
        .where(BusinessRecord.id.in_(eligible_ids()))
        .group_by(BusinessRecord.country_code, city)
        .order_by(BusinessRecord.country_code.nulls_last(), city.nulls_last())
    )


def filtered_statement(
    *,
    directory_url: str | None = None,
    country_code: str | None = None,
    city: str | None = None,
):
    if directory_url is not None:
        if country_code is not None or city is not None:
            raise PersistenceValidationError("Choose one export filter.")
        try:
            ids = eligible_ids(directory_url)
        except ValueError as exc:
            raise PersistenceValidationError("Invalid directory URL.") from exc
        filters = [BusinessRecord.id.in_(ids)]
    else:
        filters = [BusinessRecord.id.in_(eligible_ids())]
        if country_code == "others":
            if city is not None:
                raise PersistenceValidationError("Others does not accept a city.")
            filters.append(BusinessRecord.country_code.is_(None))
        else:
            try:
                code = validate_country_code(country_code)
            except (TypeError, ValueError) as exc:
                raise PersistenceValidationError("Invalid actual country.") from exc
            validate_business_city(city)
            filters.append(BusinessRecord.country_code == code)
            filters.append(
                BusinessRecord.city.is_(None)
                if city is None
                else BusinessRecord.city == city
            )
    return (
        select(BusinessRecord)
        .where(*filters)
        .options(
            selectinload(BusinessRecord.contacts).selectinload(
                BusinessContactRecord.sources
            ),
            selectinload(BusinessRecord.sources),
        )
        .order_by(BusinessRecord.created_at, BusinessRecord.id)
        .limit(MAX_EXPORT_ROWS + 1)
    )


def export_filtered(session: Session, path: str, *, file_format: str, **filters) -> int:
    if file_format not in ("csv", "xlsx"):
        raise PersistenceValidationError("Unsupported export format.")
    records = session.scalars(filtered_statement(**filters)).all()
    if len(records) > MAX_EXPORT_ROWS:
        raise PersistenceValidationError("Export exceeds maximum size.")
    businesses = [complete_record_to_business(record) for record in records]
    if filters.get("directory_url") is not None:
        for business in businesses:
            business.emails = prioritize_website_emails(
                business.website, business.emails
            )
    exporter = (
        export_businesses_to_csv if file_format == "csv" else export_businesses_to_excel
    )
    exporter(businesses, path)
    return len(businesses)
