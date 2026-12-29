from unittest.mock import MagicMock
from uuid import uuid4

from fastapi.testclient import TestClient

from src.lead_intelligence.api.app import create_app
from src.lead_intelligence.api.auth import AuthConfig, require_user
from src.lead_intelligence.api.dependencies import get_session
from src.lead_intelligence.auth.service import Principal

HEADERS = {"X-BLI-CSRF": "1", "Origin": "https://localhost"}


def test_campaign_endpoints_require_authentication():
    app = create_app(engine_factory=MagicMock(), auth_config=AuthConfig())
    with TestClient(app, base_url="https://localhost") as client:
        response = client.get("/api/v1/email-campaigns")

    assert response.status_code == 401
    assert response.json()["detail"] == "Authentication required"


def test_launch_fails_closed_even_after_campaign_authorization():
    principal = Principal(uuid4(), "employee", "Employee", "employee", False)
    session = MagicMock()
    session.scalar.return_value = MagicMock()
    app = create_app(engine_factory=MagicMock(), auth_config=AuthConfig())
    app.dependency_overrides[require_user] = lambda: principal
    app.dependency_overrides[get_session] = lambda: session

    with TestClient(app, base_url="https://localhost") as client:
        response = client.post(
            f"/api/v1/email-campaigns/{uuid4()}/launch", headers=HEADERS
        )

    assert response.status_code == 503
    assert "delivery is disabled" in response.json()["detail"]
    session.scalar.assert_called_once()
    assert "email_campaigns.created_by" in str(session.scalar.call_args.args[0])
    assert not hasattr(app.state, "email_provider")
    assert not hasattr(app.state, "email_worker")


def test_campaign_config_returns_non_secret_status_and_placeholders():
    from src.lead_intelligence.api.email_campaigns import get_smtp_config
    from src.lead_intelligence.email_campaigns.sender import SmtpConfig

    principal = Principal(uuid4(), "employee", "Employee", "employee", False)
    app = create_app(engine_factory=MagicMock(), auth_config=AuthConfig())
    app.dependency_overrides[require_user] = lambda: principal
    app.dependency_overrides[get_smtp_config] = lambda: SmtpConfig(
        enabled=True,
        host="smtp.example.com",
        username="hidden-user",
        password="super-secret-password",
        default_sender_email="sales@company.example",
        default_sender_name="Sales Team",
    )

    with TestClient(app, base_url="https://localhost") as client:
        response = client.get("/api/v1/email-campaigns/config")

    assert response.status_code == 200
    data = response.json()
    assert data["sending_enabled"] is True
    assert data["provider"] == "smtp"
    assert data["default_sender_email"] == "sales@company.example"
    assert "business_name" in data["placeholders"]
    assert "location" in data["placeholders"]
    assert "super-secret-password" not in response.text
    assert "hidden-user" not in response.text


def test_campaign_config_prefers_brevo_https_without_exposing_key():
    from src.lead_intelligence.api.email_campaigns import get_smtp_config
    from src.lead_intelligence.email_campaigns.sender import SmtpConfig

    principal = Principal(uuid4(), "employee", "Employee", "employee", False)
    app = create_app(engine_factory=MagicMock(), auth_config=AuthConfig())
    app.dependency_overrides[require_user] = lambda: principal
    app.dependency_overrides[get_smtp_config] = lambda: SmtpConfig(
        enabled=True,
        brevo_api_key="xkeysib-never-leak-this",
        default_sender_email="sales@company.example",
    )

    with TestClient(app, base_url="https://localhost") as client:
        response = client.get("/api/v1/email-campaigns/config")

    assert response.status_code == 200
    assert response.json()["provider"] == "brevo"
    assert response.json()["sending_enabled"] is True
    assert "xkeysib-never-leak-this" not in response.text


def test_launch_sends_individual_emails_when_smtp_is_enabled():
    from datetime import UTC, datetime
    from types import SimpleNamespace
    from unittest.mock import patch

    from src.lead_intelligence.api.email_campaigns import get_smtp_config
    from src.lead_intelligence.email_campaigns.sender import SmtpConfig

    now = datetime.now(UTC)
    owner_id = uuid4()
    campaign_id = uuid4()
    r1_id = uuid4()
    r2_id = uuid4()
    campaign = SimpleNamespace(
        id=campaign_id,
        created_by=owner_id,
        name="Partner outreach",
        status="ready",
        sender_name="Aspiration Asia",
        sender_email="sales@company.example",
        reply_to_email="info@company.example",
        subject_template="Hello {business_name}",
        body_text_template="Hi {business_name} in {location}.",
        lawful_basis_confirmed=True,
        launch_confirmed_by=None,
        launch_confirmed_at=None,
        queued_at=None,
        completed_at=None,
        created_at=now,
        updated_at=now,
    )
    recipients = [
        SimpleNamespace(
            id=r1_id,
            campaign_id=campaign_id,
            business_name="Alpha Tours",
            email="alpha@example.com",
            city="London",
            country="United Kingdom",
            website=None,
            contact_person=None,
            address=None,
            category=None,
            phone=None,
            status="pending",
            attempts=0,
            claimed_at=None,
            sent_at=None,
            provider_message_id=None,
            last_error_code=None,
        ),
        SimpleNamespace(
            id=r2_id,
            campaign_id=campaign_id,
            business_name="Beta Treks",
            email="beta@example.com",
            city="Kathmandu",
            country="Nepal",
            website=None,
            contact_person=None,
            address=None,
            category=None,
            phone=None,
            status="pending",
            attempts=0,
            claimed_at=None,
            sent_at=None,
            provider_message_id=None,
            last_error_code=None,
        ),
    ]

    session = MagicMock()
    session.scalar.side_effect = [
        campaign,  # get_campaign
        0,  # suppressed_count
        campaign,  # locked claim
        campaign,  # record_send_results get_campaign
        recipients[0],  # recipient 1
        recipients[1],  # recipient 2
        0,  # remaining pending after send
        0,  # remaining pending response
    ]
    session.scalars.return_value.all.return_value = recipients

    class _Tx:
        def __enter__(self):
            return session

        def __exit__(self, *_args):
            return False

    fake_engine = MagicMock()
    principal = Principal(owner_id, "employee", "Employee", "employee", False)
    app = create_app(engine_factory=lambda: fake_engine, auth_config=AuthConfig())
    app.dependency_overrides[require_user] = lambda: principal
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_smtp_config] = lambda: SmtpConfig(
        enabled=True, host="smtp.example.com", send_delay_seconds=0.0
    )

    fake_sender = MagicMock()
    fake_sender.send_batch.return_value = [
        (True, "<id1@company.example>", None),
        (False, None, "smtp_recipient_refused"),
    ]

    with (
        patch(
            "src.lead_intelligence.api.email_campaigns.get_email_sender",
            return_value=fake_sender,
        ),
        TestClient(app, base_url="https://localhost") as client,
    ):
        app.state.session_factory = MagicMock(side_effect=lambda: _Tx())
        app.state.session_factory.begin = MagicMock(side_effect=lambda: _Tx())
        response = client.post(
            f"/api/v1/email-campaigns/{campaign_id}/launch", headers=HEADERS
        )

    assert response.status_code == 200
    body = response.json()
    assert body == {
        "status": "paused",
        "attempted": 2,
        "sent": 1,
        "failed": 1,
        "skipped_suppressed": 0,
        "remaining_pending": 0,
    }
    sent_payloads = fake_sender.send_batch.call_args.args[0]
    assert [p.recipient_email for p in sent_payloads] == [
        "alpha@example.com",
        "beta@example.com",
    ]
    assert sent_payloads[0].subject == "Hello Alpha Tours"
    assert sent_payloads[0].body_text == "Hi Alpha Tours in London, United Kingdom."
    assert sent_payloads[1].subject == "Hello Beta Treks"
    assert sent_payloads[1].body_text == "Hi Beta Treks in Kathmandu, Nepal."
