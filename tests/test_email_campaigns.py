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


def test_xlsx_export_with_multiple_emails_splits_rows_and_ignores_extra_columns():
    data = _xlsx(
        [
            [
                "Business Name",
                "Address",
                "Emails",
                "Phone Numbers",
                "Website",
                "Category",
                "City",
                "Country",
                "Lead Score",
                "Lead Quality",
            ],
            [
                "Himalayan Treks",
                "Thamel 12",
                (
                    "sales@himalayan.example; info@himalayan.example, "
                    "ops@himalayan.example"
                ),
                "+977-1-5550100",
                "https://himalayan.example",
                "Tour Operator",
                "Kathmandu",
                "Nepal",
                "90",
                "High",
            ],
        ]
    )

    preview = preview_recipient_file(data, "xlsx")

    assert preview.total_rows == 1
    assert preview.errors == ()
    assert len(preview.recipients) == 3
    assert [r.normalized_email for r in preview.recipients] == [
        "sales@himalayan.example",
        "info@himalayan.example",
        "ops@himalayan.example",
    ]
    assert all(r.business_name == "Himalayan Treks" for r in preview.recipients)
    assert all(r.city == "Kathmandu" for r in preview.recipients)
    assert all(r.address == "Thamel 12" for r in preview.recipients)
    assert all(r.category == "Tour Operator" for r in preview.recipients)
    assert all(r.phone == "+977-1-5550100" for r in preview.recipients)


def test_csv_with_only_email_column_derives_business_name_from_domain():
    data = b"Email\nhello@alpine-guides.example\n"

    preview = preview_recipient_file(data, "csv")

    assert preview.total_rows == 1
    assert preview.errors == ()
    assert preview.recipients[0].business_name == "alpine-guides.example"
    assert preview.recipients[0].normalized_email == "hello@alpine-guides.example"


def test_enhanced_placeholders_render_location_email_and_contact_fields():
    template = (
        "Hi {business_name} in {location} ({category}) - {email} / {phone} / {address}"
    )

    validate_template(template)
    rendered = render_plain_text(
        template,
        {
            "business_name": "Peak Tours",
            "city": "Pokhara",
            "country": "Nepal",
            "category": "Trekking",
            "email": "info@peak.example",
            "phone": "+977-61-123456",
            "address": "Lakeside Rd",
        },
    )

    assert rendered == (
        "Hi Peak Tours in Pokhara, Nepal (Trekking) - "
        "info@peak.example / +977-61-123456 / Lakeside Rd"
    )


def test_manual_recipient_add_splits_multiple_emails_and_reports_invalid():
    session = Mock()
    campaign = Mock(status="draft")
    session.scalar.return_value = campaign
    session.scalars.side_effect = [
        Mock(all=Mock(return_value=[])),
        Mock(all=Mock(return_value=["one@example.com", "two@example.com"])),
    ]

    added, suppressed, skipped, invalid = EmailCampaignService(
        session
    ).add_manual_recipients(
        uuid4(),
        uuid4(),
        email="one@example.com; bad-email, two@example.com",
        business_name="Example Co",
    )

    assert (added, suppressed, skipped) == (2, 0, 0)
    assert invalid == ["bad-email"]


def test_update_sender_validates_email_and_rejects_crlf():
    session = Mock()
    campaign = Mock(status="draft")
    session.scalar.return_value = campaign
    service = EmailCampaignService(session)

    service.update_sender(
        uuid4(),
        uuid4(),
        sender_name="Aspiration Asia",
        sender_email="Sales@Example.com",
        reply_to_email="info@example.com",
    )
    assert campaign.sender_name == "Aspiration Asia"
    assert campaign.sender_email == "sales@example.com"
    assert campaign.reply_to_email == "info@example.com"

    with pytest.raises(ValueError, match="line breaks"):
        service.update_sender(
            uuid4(),
            uuid4(),
            sender_name="Bad\r\nHeader",
            sender_email="sales@example.com",
            reply_to_email=None,
        )

    with pytest.raises(ValueError, match="Invalid sender email"):
        service.update_sender(
            uuid4(),
            uuid4(),
            sender_name="Team",
            sender_email="not-an-email",
            reply_to_email=None,
        )


def test_smtp_sender_sends_individual_messages_and_isolates_failures():
    from unittest.mock import patch

    from src.lead_intelligence.email_campaigns.sender import (
        OutboundEmail,
        SmtpConfig,
        SmtpEmailSender,
        build_email_message,
    )

    msg = build_email_message(
        OutboundEmail(
            sender_email="sales@company.example",
            sender_name="Company\r\nBcc: evil@attacker.example",
            reply_to_email="reply@company.example",
            recipient_email="owner@biz1.example",
            subject="Hello\r\nSubject-Inject: bad",
            body_text="Hi there",
        )
    )
    assert msg["To"] == "owner@biz1.example"
    assert msg["Reply-To"] == "reply@company.example"
    assert "\r" not in msg["Subject"] and "\n" not in msg["Subject"]
    assert "\r" not in msg["From"] and "\n" not in msg["From"]

    config = SmtpConfig(
        enabled=True,
        host="smtp.example.com",
        port=587,
        security="starttls",
        username="user",
        password="secret",
        allowed_senders=frozenset({"sales@company.example"}),
        send_delay_seconds=0.0,
    )
    fake_client = Mock()
    fake_client.send_message.side_effect = [{}, {"bad@biz2.example": (550, b"No")}]

    with patch.object(SmtpEmailSender, "_open_client", return_value=fake_client):
        results = SmtpEmailSender(config).send_batch(
            [
                OutboundEmail(
                    sender_email="sales@company.example",
                    recipient_email="owner@biz1.example",
                    subject="S1",
                    body_text="B1",
                ),
                OutboundEmail(
                    sender_email="sales@company.example",
                    recipient_email="bad@biz2.example",
                    subject="S2",
                    body_text="B2",
                ),
                OutboundEmail(
                    sender_email="unapproved@other.example",
                    recipient_email="owner@biz3.example",
                    subject="S3",
                    body_text="B3",
                ),
            ]
        )

    assert results[0][0] is True and results[0][1] is not None
    assert results[1] == (False, None, "smtp_recipient_refused")
    assert results[2] == (False, None, "sender_not_allowed")
    assert fake_client.send_message.call_count == 2
    sent_tos = [call.args[0]["To"] for call in fake_client.send_message.call_args_list]
    assert sent_tos == ["owner@biz1.example", "bad@biz2.example"]
    fake_client.quit.assert_called_once()


def test_brevo_sender_sends_over_https_and_maps_errors():
    import json

    import httpx

    from src.lead_intelligence.email_campaigns.sender import (
        BrevoEmailSender,
        OutboundEmail,
        SmtpConfig,
        create_email_sender,
    )

    config = SmtpConfig(
        enabled=True,
        brevo_api_key="xkeysib-test-key",
        host="smtp.gmail.com",
        send_delay_seconds=0.0,
    )
    assert config.active_provider == "brevo"
    assert isinstance(create_email_sender(config), BrevoEmailSender)

    seen_requests: list[httpx.Request] = []
    responses = iter(
        [
            httpx.Response(201, json={"messageId": "<brevo-1@example.com>"}),
            httpx.Response(401, json={"message": "unauthorized"}),
            httpx.Response(429, json={"message": "rate limit"}),
            httpx.Response(400, json={"message": "bad sender"}),
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        return next(responses)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        results = BrevoEmailSender(config, client=client).send_batch(
            [
                OutboundEmail(
                    sender_email="sales@company.example",
                    sender_name="Aspiration Asia",
                    reply_to_email="info@company.example",
                    recipient_email=f"biz{i}@example.com",
                    subject="Hello\r\nInjected: bad",
                    body_text="Hi there",
                )
                for i in range(4)
            ]
        )
    finally:
        client.close()

    assert results == [
        (True, "<brevo-1@example.com>", None),
        (False, None, "brevo_auth_failed"),
        (False, None, "brevo_rate_limited"),
        (False, None, "brevo_invalid_request"),
    ]
    assert str(seen_requests[0].url) == "https://api.brevo.com/v3/smtp/email"
    assert seen_requests[0].headers["api-key"] == "xkeysib-test-key"
    body = json.loads(seen_requests[0].content)
    assert body["sender"] == {
        "email": "sales@company.example",
        "name": "Aspiration Asia",
    }
    assert body["to"] == [{"email": "biz0@example.com"}]
    assert body["replyTo"] == {"email": "info@company.example"}
    assert "\r" not in body["subject"] and "\n" not in body["subject"]


def test_retry_failed_recipients_resets_status_and_updates_campaign():
    session = Mock()
    campaign = Mock(
        id=uuid4(),
        status="failed",
        lawful_basis_confirmed=True,
        subject_template="Hello",
        body_text_template="Body",
    )
    session.scalar.return_value = campaign
    session.execute.return_value = Mock(rowcount=2)

    reset_count = EmailCampaignService(session).retry_failed_recipients(
        campaign.id, uuid4()
    )

    assert reset_count == 2
    assert campaign.status == "ready"
    session.flush.assert_called_once()
