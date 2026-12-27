"""Filtered exports of distinct canonical businesses."""

import csv
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session, selectinload

from src.lead_intelligence.database.exceptions import PersistenceValidationError
from src.lead_intelligence.database.models import (
    BusinessContactRecord,
    BusinessRecord,
    BusinessSourceRecord,
    LeadGroupMembershipRecord,
    LeadGroupRecord,
    SearchJobRecord,
    SearchQueryRecord,
    SearchResultRecord,
)
from src.lead_intelligence.exporters.atomic_output import atomic_output
from src.lead_intelligence.exporters.csv_exporter import sanitize_csv_value
from src.lead_intelligence.exporters.export_validation import validate_export_text
from src.lead_intelligence.models.extraction_status import ExtractionStatus
from src.lead_intelligence.models.lead_quality import classify_lead_score
from src.lead_intelligence.utils.country_utils import validate_country_code

EXPORT_ALL_HEADERS = (
    "Business Name",
    "Country",
    "City",
    "Full Address",
    "Email",
    "Phone",
    "Website",
    "Business Category",
    "Lead Score",
    "Lead Quality",
    "Source",
    "Directory Source",
    "Requested Search Country",
    "Actual Business Country",
    "Lead Creation Date",
    "Last Updated",
    "Contact Discovery Status",
    "Verification Status",
    "Custom Lead Groups",
    "Business Record ID",
)
EXPORT_BATCH_SIZE = 500
MAX_EXCEL_DATA_ROWS = 1_048_575
MAX_COLUMN_WIDTH = 50


@dataclass(frozen=True, slots=True)
class ExportFilters:
    actual_country_codes: tuple[str, ...] = ()
    actual_city: str | None = None
    requested_country_codes: tuple[str, ...] = ()
    lead_group_ids: tuple[UUID, ...] = ()
    has_email: bool | None = None
    has_phone: bool | None = None
    has_website: bool | None = None
    complete_contact: bool | None = None
    lead_score_min: int | None = None
    lead_score_max: int | None = None
    category: str | None = None
    source_types: tuple[str, ...] = ()
    discovery_type: str | None = None
    directory_source: str | None = None
    website_status: str | None = None
    extraction_status: str | None = None
    verification_status: str | None = None
    created_from: date | None = None
    created_to: date | None = None

    def __post_init__(self) -> None:
        if (
            self.lead_score_min is not None
            and self.lead_score_max is not None
            and self.lead_score_min > self.lead_score_max
        ):
            raise PersistenceValidationError("Invalid lead score range.")
        if (
            self.created_from is not None
            and self.created_to is not None
            and self.created_from > self.created_to
        ):
            raise PersistenceValidationError("Invalid creation date range.")
        if self.extraction_status is not None and self.extraction_status not in {
            status.value for status in ExtractionStatus
        }:
            raise PersistenceValidationError("Invalid contact discovery status.")
        if any(
            source not in {"discovery", "website", "contact_page"}
            for source in self.source_types
        ):
            raise PersistenceValidationError("Invalid source type.")
        if self.discovery_type not in {None, "business_search", "website_directory"}:
            raise PersistenceValidationError("Invalid discovery source.")


def _validated_countries(values: tuple[str, ...]) -> tuple[str, ...]:
    try:
        return tuple(sorted({validate_country_code(value) for value in values}))
    except (TypeError, ValueError) as exc:
        raise PersistenceValidationError("Invalid country filter.") from exc


def normalize_filters(filters: ExportFilters) -> ExportFilters:
    if filters.actual_city is not None:
        city = filters.actual_city.strip()
        if not 1 <= len(city) <= 512 or any(ord(char) < 32 for char in city):
            raise PersistenceValidationError("Invalid actual city filter.")
    if filters.category is not None and not 1 <= len(filters.category.strip()) <= 256:
        raise PersistenceValidationError("Invalid category filter.")
    for value in (filters.website_status, filters.verification_status):
        if value is not None and (not value.strip() or len(value) > 64):
            raise PersistenceValidationError("Invalid status filter.")
    return ExportFilters(
        actual_country_codes=_validated_countries(filters.actual_country_codes),
        actual_city=filters.actual_city.strip() if filters.actual_city else None,
        requested_country_codes=_validated_countries(filters.requested_country_codes),
        lead_group_ids=tuple(dict.fromkeys(filters.lead_group_ids)),
        has_email=filters.has_email,
        has_phone=filters.has_phone,
        has_website=filters.has_website,
        complete_contact=filters.complete_contact,
        lead_score_min=filters.lead_score_min,
        lead_score_max=filters.lead_score_max,
        category=filters.category.strip() if filters.category else None,
        source_types=tuple(dict.fromkeys(filters.source_types)),
        discovery_type=filters.discovery_type,
        directory_source=filters.directory_source,
        website_status=filters.website_status,
        extraction_status=filters.extraction_status,
        verification_status=filters.verification_status,
        created_from=filters.created_from,
        created_to=filters.created_to,
    )


def _contact_exists(contact_type: str):
    return (
        select(BusinessContactRecord.id)
        .where(
            BusinessContactRecord.business_id == BusinessRecord.id,
            BusinessContactRecord.contact_type == contact_type,
        )
        .exists()
    )


def _requested_country_exists(country_codes: tuple[str, ...]):
    return (
        select(SearchResultRecord.id)
        .join(SearchJobRecord, SearchResultRecord.job_id == SearchJobRecord.id)
        .join(SearchQueryRecord, SearchJobRecord.query_id == SearchQueryRecord.id)
        .where(
            SearchResultRecord.business_id == BusinessRecord.id,
            SearchJobRecord.status.in_(("completed", "partial")),
            SearchQueryRecord.discovery_type == "business_search",
            SearchQueryRecord.country_code.in_(country_codes),
        )
        .exists()
    )


def _group_exists(group_ids: tuple[UUID, ...]):
    return (
        select(LeadGroupMembershipRecord.id)
        .where(
            LeadGroupMembershipRecord.business_id == BusinessRecord.id,
            LeadGroupMembershipRecord.group_id.in_(group_ids),
        )
        .exists()
    )


def filtered_business_statement(filters: ExportFilters):
    filters = normalize_filters(filters)
    predicates = []
    if filters.actual_country_codes:
        predicates.append(BusinessRecord.country_code.in_(filters.actual_country_codes))
    if filters.actual_city is not None:
        predicates.append(BusinessRecord.city == filters.actual_city)
    if filters.requested_country_codes:
        predicates.append(_requested_country_exists(filters.requested_country_codes))
    if filters.lead_group_ids:
        predicates.append(_group_exists(filters.lead_group_ids))
    for value, contact_type in (
        (filters.has_email, "email"),
        (filters.has_phone, "phone"),
    ):
        if value is not None:
            contact_exists = _contact_exists(contact_type)
            predicates.append(contact_exists if value else ~contact_exists)
    if filters.has_website is not None:
        website_exists = BusinessRecord.website.is_not(None) & (
            func.length(func.trim(BusinessRecord.website)) > 0
        )
        predicates.append(website_exists if filters.has_website else ~website_exists)
    if filters.complete_contact is not None:
        website_present = and_(
            BusinessRecord.website.is_not(None),
            func.length(func.trim(BusinessRecord.website)) > 0,
        )
        complete = and_(
            _contact_exists("email"),
            _contact_exists("phone"),
            website_present,
        )
        predicates.append(complete if filters.complete_contact else ~complete)
    if filters.lead_score_min is not None:
        predicates.append(BusinessRecord.lead_score >= filters.lead_score_min)
    if filters.lead_score_max is not None:
        predicates.append(BusinessRecord.lead_score <= filters.lead_score_max)
    if filters.category:
        predicates.append(BusinessRecord.category.ilike(f"%{filters.category}%"))
    if filters.source_types:
        predicates.append(
            select(BusinessSourceRecord.id)
            .where(
                BusinessSourceRecord.business_id == BusinessRecord.id,
                BusinessSourceRecord.source_type.in_(filters.source_types),
            )
            .exists()
        )
    if filters.directory_source:
        predicates.append(
            select(SearchResultRecord.id)
            .join(SearchJobRecord, SearchResultRecord.job_id == SearchJobRecord.id)
            .join(SearchQueryRecord, SearchJobRecord.query_id == SearchQueryRecord.id)
            .where(
                SearchResultRecord.business_id == BusinessRecord.id,
                SearchJobRecord.status.in_(("completed", "partial")),
                SearchQueryRecord.discovery_type == "website_directory",
                SearchQueryRecord.directory_url == filters.directory_source,
            )
            .exists()
        )
    if filters.discovery_type:
        predicates.append(
            select(SearchResultRecord.id)
            .join(SearchJobRecord, SearchJobRecord.id == SearchResultRecord.job_id)
            .join(SearchQueryRecord, SearchQueryRecord.id == SearchJobRecord.query_id)
            .where(
                SearchResultRecord.business_id == BusinessRecord.id,
                SearchJobRecord.status.in_(("completed", "partial")),
                SearchQueryRecord.discovery_type == filters.discovery_type,
            )
            .exists()
        )
    if filters.website_status is not None:
        predicates.append(BusinessRecord.website_status == filters.website_status)
    if filters.extraction_status is not None:
        predicates.append(BusinessRecord.extraction_status == filters.extraction_status)
    if filters.verification_status is not None:
        predicates.append(
            select(BusinessSourceRecord.id)
            .where(
                BusinessSourceRecord.business_id == BusinessRecord.id,
                BusinessSourceRecord.verification_status == filters.verification_status,
            )
            .exists()
        )
    if filters.created_from is not None:
        predicates.append(
            BusinessRecord.created_at
            >= datetime.combine(filters.created_from, time.min, UTC)
        )
    if filters.created_to is not None:
        predicates.append(
            BusinessRecord.created_at
            < datetime.combine(filters.created_to + timedelta(days=1), time.min, UTC)
        )
    return (
        select(BusinessRecord)
        .where(and_(*predicates) if predicates else True)
        .options(
            selectinload(BusinessRecord.contacts).selectinload(
                BusinessContactRecord.sources
            ),
            selectinload(BusinessRecord.sources),
        )
        .order_by(BusinessRecord.created_at, BusinessRecord.id)
    )


def count_filtered_businesses(session: Session, filters: ExportFilters) -> int:
    statement = select(func.count(BusinessRecord.id)).where(
        filtered_business_statement(filters).whereclause
    )
    return int(session.scalar(statement) or 0)


def _batch_metadata(session: Session, business_ids: list[UUID]):
    group_names: dict[UUID, list[str]] = defaultdict(list)
    groups = session.execute(
        select(LeadGroupMembershipRecord.business_id, LeadGroupRecord.name)
        .join(LeadGroupRecord, LeadGroupRecord.id == LeadGroupMembershipRecord.group_id)
        .where(LeadGroupMembershipRecord.business_id.in_(business_ids))
        .order_by(LeadGroupRecord.normalized_name, LeadGroupRecord.id)
    )
    for business_id, name in groups:
        group_names[business_id].append(name)

    requested_countries: dict[UUID, set[str]] = defaultdict(set)
    directory_sources: dict[UUID, set[str]] = defaultdict(set)
    searches = session.execute(
        select(
            SearchResultRecord.business_id,
            SearchQueryRecord.discovery_type,
            SearchQueryRecord.country_code,
            SearchQueryRecord.directory_url,
        )
        .join(SearchJobRecord, SearchJobRecord.id == SearchResultRecord.job_id)
        .join(SearchQueryRecord, SearchQueryRecord.id == SearchJobRecord.query_id)
        .where(
            SearchResultRecord.business_id.in_(business_ids),
            SearchJobRecord.status.in_(("completed", "partial")),
        )
    )
    for business_id, discovery_type, country_code, directory_url in searches:
        if discovery_type == "business_search" and country_code:
            requested_countries[business_id].add(country_code)
        if discovery_type == "website_directory" and directory_url:
            directory_sources[business_id].add(directory_url)
    return group_names, requested_countries, directory_sources


def _safe_website_hyperlink(value: str | None) -> str | None:
    if not value:
        return None
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme in {"http", "https"}
            and parsed.hostname
            and parsed.username is None
            and parsed.password is None
        ):
            return value
    except ValueError:
        return None
    return None


def _row(record: BusinessRecord, groups, requested, directories) -> list:
    contacts = record.contacts
    emails = sorted(
        contact.value for contact in contacts if contact.contact_type == "email"
    )
    phones = sorted(
        contact.value for contact in contacts if contact.contact_type == "phone"
    )
    sources = sorted(
        {f"{source.source_type}: {source.source_url}" for source in record.sources}
    )
    verifications = sorted({source.verification_status for source in record.sources})
    return [
        record.name,
        record.country,
        record.city,
        record.address,
        "; ".join(emails) or None,
        "; ".join(phones) or None,
        record.website,
        record.category,
        record.lead_score,
        classify_lead_score(record.lead_score).value
        if record.lead_score is not None
        else None,
        "; ".join(sources) or None,
        "; ".join(sorted(directories.get(record.id, set()))) or None,
        "; ".join(sorted(requested.get(record.id, set()))) or None,
        record.country_code,
        record.created_at,
        record.updated_at,
        record.extraction_status,
        "; ".join(verifications) or "unknown",
        "; ".join(groups.get(record.id, [])) or None,
        str(record.id),
    ]


def iter_export_rows(
    session: Session,
    filters: ExportFilters,
    *,
    batch_size: int = EXPORT_BATCH_SIZE,
):
    if not 1 <= batch_size <= 2000:
        raise PersistenceValidationError("Invalid export batch size.")
    statement = filtered_business_statement(filters).execution_options(
        yield_per=batch_size
    )
    result = session.scalars(statement)
    while batch := result.fetchmany(batch_size):
        group_names, requested, directories = _batch_metadata(
            session, [record.id for record in batch]
        )
        for record in batch:
            yield _row(record, group_names, requested, directories)


def _xlsx_cell(worksheet, value, *, column: int, row_number: int):
    if isinstance(value, datetime) and value.tzinfo is not None:
        value = value.astimezone(UTC).replace(tzinfo=None)
    cell = WriteOnlyCell(worksheet, value=value)
    if isinstance(value, str):
        validate_export_text(value, excel=True)
        cell.data_type = "s"
    elif isinstance(value, datetime):
        cell.number_format = "yyyy-mm-dd hh:mm"
    if column == 7:
        href = _safe_website_hyperlink(value)
        if href:
            cell.hyperlink = href
            cell.font = Font(color="0563C1", underline="single")
    cell.alignment = Alignment(vertical="top", wrap_text=True)
    if row_number % 2 == 0:
        cell.fill = PatternFill(fill_type="solid", fgColor="F2F6FA")
    return cell


def _export_xlsx(rows, output_path: str) -> int:
    workbook = Workbook(write_only=True)
    row_count = 0
    widths = [len(header) for header in EXPORT_ALL_HEADERS]
    worksheet = None
    try:
        with atomic_output(output_path, ".xlsx") as temporary_path:
            for row in rows:
                if worksheet is None or row_count % MAX_EXCEL_DATA_ROWS == 0:
                    worksheet = workbook.create_sheet(
                        f"Leads {row_count // MAX_EXCEL_DATA_ROWS + 1}"
                    )
                    worksheet.freeze_panes = "A2"
                    worksheet.append(
                        [
                            _xlsx_header(worksheet, header)
                            for header in EXPORT_ALL_HEADERS
                        ]
                    )
                row_count += 1
                worksheet.append(
                    [
                        _xlsx_cell(
                            worksheet, value, column=index, row_number=row_count + 1
                        )
                        for index, value in enumerate(row, start=1)
                    ]
                )
                for index, value in enumerate(row):
                    if value is not None:
                        widths[index] = min(
                            MAX_COLUMN_WIDTH,
                            max(widths[index], len(str(value)) + 2),
                        )
            if worksheet is None:
                worksheet = workbook.create_sheet("Leads 1")
                worksheet.freeze_panes = "A2"
                worksheet.append(
                    [_xlsx_header(worksheet, header) for header in EXPORT_ALL_HEADERS]
                )
            for sheet_index, sheet in enumerate(workbook.worksheets):
                sheet_rows = min(
                    MAX_EXCEL_DATA_ROWS,
                    max(0, row_count - sheet_index * MAX_EXCEL_DATA_ROWS),
                )
                sheet.auto_filter.ref = (
                    f"A1:{get_column_letter(len(EXPORT_ALL_HEADERS))}{sheet_rows + 1}"
                )
                for index, width in enumerate(widths, start=1):
                    sheet.column_dimensions[get_column_letter(index)].width = width
            workbook.save(temporary_path)
    finally:
        workbook.close()
    return row_count


def _xlsx_header(worksheet, value: str):
    cell = WriteOnlyCell(worksheet, value=value)
    cell.font = Font(bold=True, color="FFFFFF", size=11)
    cell.fill = PatternFill(fill_type="solid", fgColor="1F4E78")
    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    return cell


def _export_csv(rows, output_path: str) -> int:
    row_count = 0
    with atomic_output(output_path, ".csv") as temporary_path:
        with Path(temporary_path).open(
            "w", newline="", encoding="utf-8-sig"
        ) as csv_file:
            writer = csv.writer(csv_file, quoting=csv.QUOTE_ALL)
            writer.writerow(EXPORT_ALL_HEADERS)
            for row in rows:
                writer.writerow(
                    [
                        sanitize_csv_value(
                            value.isoformat() if isinstance(value, datetime) else value
                        )
                        for value in row
                    ]
                )
                row_count += 1
    return row_count


def export_all_filtered(
    session: Session,
    output_path: str,
    *,
    file_format: str,
    filters: ExportFilters,
) -> int:
    if file_format not in {"xlsx", "csv"}:
        raise PersistenceValidationError("Unsupported export format.")
    rows = iter_export_rows(session, filters)
    if file_format == "csv":
        return _export_csv(rows, output_path)
    return _export_xlsx(rows, output_path)
