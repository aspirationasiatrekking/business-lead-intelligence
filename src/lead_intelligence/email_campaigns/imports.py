"""Bounded parsing and validation for campaign recipient spreadsheets."""

import csv
import io
import re
import zipfile
import zlib
from dataclasses import dataclass
from typing import Literal
from uuid import UUID
from xml.etree.ElementTree import ParseError

from email_validator import EmailNotValidError, validate_email
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

MAX_IMPORT_BYTES = 5 * 1024 * 1024
MAX_IMPORT_ROWS = 1000
MAX_IMPORT_COLUMNS = 32
MAX_CELL_LENGTH = 10_000
MAX_XLSX_UNCOMPRESSED_BYTES = 20 * 1024 * 1024

_HEADER_ALIASES = {
    "business": "business_name",
    "business name": "business_name",
    "business_name": "business_name",
    "company": "business_name",
    "company name": "business_name",
    "company_name": "business_name",
    "email": "email",
    "email address": "email",
    "email_address": "email",
    "country": "country",
    "city": "city",
    "website": "website",
    "contact": "contact_person",
    "contact person": "contact_person",
    "contact_person": "contact_person",
}
_ALLOWED_FIELDS = frozenset(
    {"business_name", "email", "country", "city", "website", "contact_person"}
)
_HEADER_NORMALIZER = re.compile(r"\s+")


@dataclass(frozen=True, slots=True)
class CampaignRecipientInput:
    business_name: str
    email: str
    normalized_email: str
    source_business_id: UUID | None = None
    country: str | None = None
    city: str | None = None
    website: str | None = None
    contact_person: str | None = None


@dataclass(frozen=True, slots=True)
class ImportRowError:
    row: int
    message: str


@dataclass(frozen=True, slots=True)
class ImportPreview:
    recipients: tuple[CampaignRecipientInput, ...]
    errors: tuple[ImportRowError, ...]
    total_rows: int


class ImportFormatError(ValueError):
    """The uploaded spreadsheet is malformed or outside the supported bounds."""


def _clean_cell(value: object, *, field: str, required: bool = False) -> str | None:
    if value is None:
        if required:
            raise ValueError(f"{field} is required")
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field} must be text")
    text = str(value).strip()
    if not text:
        if required:
            raise ValueError(f"{field} is required")
        return None
    if len(text) > MAX_CELL_LENGTH:
        raise ValueError(f"{field} is too long")
    return text


def _bounded(value: str | None, *, field: str, limit: int) -> str | None:
    if value is not None and len(value) > limit:
        raise ValueError(f"{field} is too long")
    return value


def _normalize_headers(values: tuple[object, ...]) -> tuple[str | None, ...]:
    if len(values) > MAX_IMPORT_COLUMNS:
        raise ImportFormatError("The file contains too many columns")
    headers: list[str | None] = []
    seen: set[str] = set()
    for value in values:
        raw = _clean_cell(value, field="Header")
        if raw is None:
            headers.append(None)
            continue
        normalized = _HEADER_NORMALIZER.sub(" ", raw.casefold()).strip()
        field = _HEADER_ALIASES.get(normalized)
        if field is None:
            raise ImportFormatError("Unsupported column header")
        if field in seen:
            raise ImportFormatError("The file contains duplicate mapped columns")
        seen.add(field)
        headers.append(field)
    if not {"business_name", "email"}.issubset(seen):
        raise ImportFormatError("Required columns: business name and email")
    return tuple(headers)


def _rows_from_csv(
    data: bytes,
) -> tuple[tuple[str | None, ...], list[tuple[int, tuple[object, ...]]]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ImportFormatError("CSV must use UTF-8 encoding") from exc
    try:
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        header_values = next(reader)
        headers = _normalize_headers(tuple(header_values))
        rows: list[tuple[int, tuple[object, ...]]] = []
        for row_number, row in enumerate(reader, start=2):
            if not row or all(not cell.strip() for cell in row):
                continue
            if row_number > MAX_IMPORT_ROWS + 1:
                raise ImportFormatError("The file exceeds the 1,000-row limit")
            rows.append((row_number, tuple(row)))
    except (csv.Error, StopIteration) as exc:
        raise ImportFormatError("The CSV file is empty or malformed") from exc
    return headers, rows


def _rows_from_xlsx(
    data: bytes,
) -> tuple[tuple[str | None, ...], list[tuple[int, tuple[object, ...]]]]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if (
                len(infos) > 200
                or sum(info.file_size for info in infos) > MAX_XLSX_UNCOMPRESSED_BYTES
            ):
                raise ImportFormatError("The workbook exceeds the supported size")
            if any(info.flag_bits & 0x1 for info in infos):
                raise ImportFormatError("Encrypted workbooks are not supported")
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        try:
            if not workbook.worksheets:
                raise ImportFormatError("The workbook has no worksheets")
            sheet = workbook.worksheets[0]
            row_iter = sheet.iter_rows(
                min_row=1,
                max_row=MAX_IMPORT_ROWS + 2,
                max_col=MAX_IMPORT_COLUMNS + 1,
                values_only=True,
            )
            header_values = next(row_iter, None)
            if header_values is None:
                raise ImportFormatError("The workbook is empty")
            if len(header_values) > MAX_IMPORT_COLUMNS and any(
                value is not None for value in header_values[MAX_IMPORT_COLUMNS:]
            ):
                raise ImportFormatError("The file contains too many columns")
            headers = _normalize_headers(tuple(header_values[:MAX_IMPORT_COLUMNS]))
            rows: list[tuple[int, tuple[object, ...]]] = []
            for row_number, values in enumerate(row_iter, start=2):
                if len(values) > MAX_IMPORT_COLUMNS and any(
                    value is not None for value in values[MAX_IMPORT_COLUMNS:]
                ):
                    raise ImportFormatError("The file contains too many columns")
                row = tuple(values[:MAX_IMPORT_COLUMNS])
                if all(value is None or str(value).strip() == "" for value in row):
                    continue
                if row_number > MAX_IMPORT_ROWS + 1:
                    raise ImportFormatError("The file exceeds the 1,000-row limit")
                rows.append((row_number, row))
        finally:
            workbook.close()
    except ImportFormatError:
        raise
    except (
        OSError,
        ValueError,
        zipfile.BadZipFile,
        KeyError,
        InvalidFileException,
        ParseError,
        zlib.error,
    ) as exc:
        raise ImportFormatError("The XLSX file is malformed") from exc
    return headers, rows


def preview_recipient_file(
    data: bytes, file_format: Literal["csv", "xlsx"]
) -> ImportPreview:
    """Parse a bounded file and return only syntactically valid recipient rows."""

    if not data or len(data) > MAX_IMPORT_BYTES:
        raise ImportFormatError("The file must be between 1 byte and 5 MiB")
    if file_format == "csv":
        headers, rows = _rows_from_csv(data)
    elif file_format == "xlsx":
        headers, rows = _rows_from_xlsx(data)
    else:
        raise ImportFormatError("Unsupported file format")

    recipients: list[CampaignRecipientInput] = []
    errors: list[ImportRowError] = []
    seen_emails: set[str] = set()
    for row_number, values in rows:
        if len(values) > len(headers) and any(
            value is not None and str(value).strip() for value in values[len(headers) :]
        ):
            errors.append(ImportRowError(row_number, "Unexpected extra data"))
            continue
        cells = dict(zip(headers, values, strict=False))
        try:
            business_name = _clean_cell(
                cells.get("business_name"), field="Business name", required=True
            )
            email = _clean_cell(cells.get("email"), field="Email", required=True)
            if business_name is None or email is None:
                raise ValueError("Business name and email are required")
            if len(business_name) > 300:
                raise ValueError("Business name is too long")
            try:
                normalized_email = validate_email(
                    email, check_deliverability=False
                ).normalized.lower()
            except EmailNotValidError as exc:
                raise ValueError("Invalid email address") from exc
            if normalized_email in seen_emails:
                raise ValueError("Duplicate email in this file")
            seen_emails.add(normalized_email)
            recipients.append(
                CampaignRecipientInput(
                    business_name=business_name,
                    email=email,
                    normalized_email=normalized_email,
                    country=_bounded(
                        _clean_cell(cells.get("country"), field="Country"),
                        field="Country",
                        limit=128,
                    ),
                    city=_bounded(
                        _clean_cell(cells.get("city"), field="City"),
                        field="City",
                        limit=256,
                    ),
                    website=_bounded(
                        _clean_cell(cells.get("website"), field="Website"),
                        field="Website",
                        limit=2048,
                    ),
                    contact_person=_bounded(
                        _clean_cell(
                            cells.get("contact_person"), field="Contact person"
                        ),
                        field="Contact person",
                        limit=200,
                    ),
                )
            )
        except ValueError as exc:
            errors.append(ImportRowError(row_number, str(exc)))
    return ImportPreview(tuple(recipients), tuple(errors), len(rows))
