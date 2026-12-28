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
