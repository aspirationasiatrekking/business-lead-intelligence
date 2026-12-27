from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from openpyxl import Workbook

from src.lead_intelligence.database.services.email_campaigns import (
    CampaignNotFoundError,
    EmailCampaignService,
    render_plain_text,
    render_subject,
    validate_template,
)
from src.lead_intelligence.email_campaigns.imports import (
    MAX_IMPORT_ROWS,
    CampaignRecipientInput,
    ImportFormatError,
    preview_recipient_file,
)


def _xlsx(rows: list[list[str]]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    for row in rows:
        sheet.append(row)
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


def test_csv_import_normalizes_email_and_reports_invalid_and_duplicate_rows():
    data = (
        b"Business Name,Email,City\n"
        b"Example Tours,Sales@Example.com,London\n"
        b"Duplicate, sales@example.com ,Paris\n"
        b"Missing Email,,Rome\n"
    )

    preview = preview_recipient_file(data, "csv")

    assert preview.total_rows == 3
    assert len(preview.recipients) == 1
    assert preview.recipients[0].normalized_email == "sales@example.com"
    assert preview.recipients[0].city == "London"
    assert [issue.row for issue in preview.errors] == [3, 4]
    assert "Duplicate email" in preview.errors[0].message


def test_xlsx_import_reads_first_sheet_and_handles_international_text():
    data = _xlsx(
        [
            ["Company", "Email Address", "Country", "Contact Person"],
            ["旅行会社", "hello@example.jp", "日本", "山田"],
        ]
    )

    preview = preview_recipient_file(data, "xlsx")

    assert preview.total_rows == 1
    assert preview.errors == ()
    assert preview.recipients[0].business_name == "旅行会社"
    assert preview.recipients[0].country == "日本"


@pytest.mark.parametrize(
    ("data", "file_format"),
    [
        (b"", "csv"),
        (b"business,email\n" + b"x,x@example.com\n" * (MAX_IMPORT_ROWS + 1), "csv"),
        (b"not an xlsx archive", "xlsx"),
    ],
)
def test_import_rejects_empty_oversized_row_count_and_malformed_files(
    data, file_format
):
    with pytest.raises(ImportFormatError):
        preview_recipient_file(data, file_format)


def test_templates_allow_only_literal_text_and_known_placeholders():
    template = "Hello {contact_person}, from {business_name} in {city}."

    validate_template(template)
    assert (
        render_plain_text(
            template,
            {
                "contact_person": "A <script>alert(1)</script>",
                "business_name": "Example",
                "city": "London",
            },
        )
        == "Hello A <script>alert(1)</script>, from Example in London."
    )


@pytest.mark.parametrize(
    "template",
    [
        "Hello {unknown}",
        "Hello {business_name.__class__}",
        "Hello {business_name!r}",
        "Hello {business_name:>10}",
        "Hello {business_name",
    ],
)
def test_templates_reject_unknown_fields_and_format_expressions(template):
    with pytest.raises(ValueError):
        validate_template(template)


def test_personalized_subject_removes_header_control_characters():
    subject = render_subject(
        "Hello {business_name}",
        {"business_name": "Example\r\nBcc: attacker@example.com"},
    )

    assert "\r" not in subject
    assert "\n" not in subject
    assert subject == "Hello Example Bcc: attacker@example.com"


def test_campaign_lookup_is_scoped_to_owner_and_returns_not_found_for_other_users():
    session = Mock()
    session.scalar.return_value = None

    with pytest.raises(CampaignNotFoundError):
        EmailCampaignService(session).get_campaign(uuid4(), uuid4())

    statement = str(session.scalar.call_args.args[0])
    assert "email_campaigns.created_by" in statement
    assert "email_campaigns.id" in statement


def test_suppression_validates_email_before_database_access():
    session = Mock()

    with pytest.raises(ValueError, match="Invalid email"):
        EmailCampaignService(session).add_suppression("not-an-email", "manual")

    session.scalar.assert_not_called()
    session.add.assert_not_called()


def test_new_suppression_records_global_entry_and_updates_waiting_recipients():
    session = Mock()
    session.scalar.return_value = uuid4()

    inserted = EmailCampaignService(session).add_suppression(
        "Sales@Example.com", "manual"
    )

    assert inserted is True
    insert_statement = session.scalar.call_args.args[0]
    assert "email_suppressions" in str(insert_statement)
    assert "sales@example.com" in str(insert_statement.compile().params.values())
    update_statement = session.execute.call_args_list[-1].args[0]
    assert "email_campaign_recipients.status" in str(update_statement)
    assert session.flush.called


def test_suppression_identity_uses_conflict_safe_insert():
    session = Mock()
    session.scalar.return_value = None

    inserted = EmailCampaignService(session).add_suppression(
        "sales@example.com", "manual"
    )

    assert inserted is False
    session.execute.assert_called_once()
    session.flush.assert_not_called()


def test_recipient_import_serializes_suppression_checks_and_uses_unique_conflict():
    session = Mock()
    campaign = Mock(status="draft")
    session.scalar.return_value = campaign
    session.scalars.side_effect = [
        Mock(all=Mock(return_value=["sales@example.com"])),
        Mock(all=Mock(return_value=["sales@example.com"])),
    ]
    recipient = CampaignRecipientInput(
        business_name="Example",
        email="sales@example.com",
        normalized_email="sales@example.com",
    )

    counts = EmailCampaignService(session).import_recipients(
        uuid4(), uuid4(), (recipient,)
    )

    assert counts == (1, 1, 0)
    insert = session.scalars.call_args_list[1].args[0]
    assert "ON CONFLICT" in str(insert.compile()).upper()
    assert session.execute.call_count == 1


def test_stored_business_import_copies_contact_without_mutating_canonical_record():
    session = Mock()
    campaign_id = uuid4()
    owner_id = uuid4()
    business_id = uuid4()
    campaign = Mock(status="draft")
    business = SimpleNamespace(
        id=business_id,
        name="Example Tours",
        country="United Kingdom",
        city="London",
        website="https://example.test",
    )
    contact = SimpleNamespace(value="sales@example.com")
    session.scalar.return_value = campaign
    session.execute.side_effect = [
        Mock(all=Mock(return_value=[(business, contact)])),
        None,
        None,
    ]
    session.scalars.side_effect = [
        Mock(all=Mock(return_value=[])),
        Mock(all=Mock(return_value=["sales@example.com"])),
    ]

    counts = EmailCampaignService(session).import_business_contacts(
        campaign_id, owner_id, [business_id]
    )

    assert counts == (1, 0, 0, 0, 0)
    insertion = session.scalars.call_args_list[1].args[0]
    params = insertion.compile().params
    assert business_id in params.values()
    assert "bli" in params.values()
    session.add.assert_not_called()
