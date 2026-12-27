from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from openpyxl import load_workbook
from sqlalchemy.dialects import postgresql

from src.lead_intelligence.database.services.all_exports import (
    EXPORT_ALL_HEADERS,
    ExportFilters,
    _export_csv,
    _export_xlsx,
    count_filtered_businesses,
    filtered_business_statement,
    iter_export_rows,
)


def test_combined_export_filters_use_exists_and_bound_values():
    group_id = uuid4()
    statement = filtered_business_statement(
        ExportFilters(
            actual_country_codes=("de",),
            actual_city="Berlin",
            requested_country_codes=("fr",),
            lead_group_ids=(group_id,),
            has_email=True,
            has_phone=False,
            has_website=True,
            complete_contact=True,
            lead_score_min=80,
            category="travel",
            source_types=("website",),
            discovery_type="business_search",
            extraction_status="success",
            created_from=datetime(2026, 1, 1).date(),
        )
    )
    compiled = statement.compile(dialect=postgresql.dialect())
    sql = str(compiled).lower()
    assert "exists" in sql
    assert "lead_group_memberships" in sql
    assert "search_queries" in sql
    assert "business_contacts" in sql
    assert "business_sources" in sql
    assert "businesses.created_at" in sql
    assert "limit" not in sql
    assert "Berlin" in compiled.params.values()
    assert "%travel%" in compiled.params.values()


def test_export_filters_reject_invalid_ranges_and_status():
    from src.lead_intelligence.database.exceptions import PersistenceValidationError

    with pytest.raises(PersistenceValidationError):
        ExportFilters(lead_score_min=90, lead_score_max=20)
    with pytest.raises(PersistenceValidationError):
        ExportFilters(extraction_status="active")


def test_xlsx_is_valid_formatted_and_formula_safe(tmp_path):
    row = [
        '=HYPERLINK("https://bad.example")',
        "Germany",
        "Berlin",
        None,
        "sales@example.org",
        "+491234",
        "https://business.example",
        "Travel",
        85,
        "High",
        "website: https://business.example/about",
        None,
        "DE",
        "DE",
        datetime(2026, 12, 27, tzinfo=UTC),
        datetime(2026, 12, 28, tzinfo=UTC),
        "success",
        "verified",
        "Partners",
        str(uuid4()),
    ]
    path = tmp_path / "all.xlsx"
    assert _export_xlsx(iter([row]), str(path)) == 1

    workbook = load_workbook(path, data_only=False)
    worksheet = workbook["Leads 1"]
    assert tuple(cell.value for cell in worksheet[1]) == EXPORT_ALL_HEADERS
    assert worksheet.freeze_panes == "A2"
    assert worksheet.auto_filter.ref == "A1:T2"
    assert worksheet["A2"].data_type == "s"
    assert worksheet["G2"].hyperlink.target == "https://business.example"
    assert worksheet["O2"].number_format == "yyyy-mm-dd hh:mm"
    assert worksheet["O2"].value == datetime(2026, 12, 27)
    workbook.close()


def test_csv_export_sanitizes_formula_text_and_streams_rows(tmp_path):
    path = tmp_path / "all.csv"
    rows = ([f"=SUM({index})"] + [None] * 19 for index in range(6000))
    count = _export_csv(rows, str(path))
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    assert count == 6000
    assert len(lines) == 6001
    assert lines[1].startswith('"\'=SUM(0)"')


def test_count_uses_a_scalar_query():
    session = MagicMock()
    session.scalar.return_value = 41
    assert (
        count_filtered_businesses(
            session, ExportFilters(requested_country_codes=("DE",))
        )
        == 41
    )
    statement = session.scalar.call_args.args[0]
    sql = str(statement.compile(dialect=postgresql.dialect())).lower()
    assert "count(" in sql
    assert "search_results" in sql


def test_iter_export_rows_fetches_in_bounded_batches():
    business_id = uuid4()
    record = SimpleNamespace(
        id=business_id,
        name="Example business",
        country="Germany",
        city="Berlin",
        address="Main Street",
        contacts=[],
        website=None,
        category="Travel",
        lead_score=None,
        sources=[],
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        updated_at=datetime(2026, 1, 2, tzinfo=UTC),
        extraction_status="pending",
        country_code="DE",
    )
    result = MagicMock()
    result.fetchmany.side_effect = [[record], []]
    session = MagicMock()
    session.scalars.return_value = result
    session.execute.side_effect = [iter([]), iter([])]

    rows = list(iter_export_rows(session, ExportFilters(), batch_size=1))
    assert len(rows) == 1
    assert rows[0][0] == "Example business"
    assert rows[0][-1] == str(business_id)
    assert result.fetchmany.call_count == 2
    assert session.execute.call_count == 2
