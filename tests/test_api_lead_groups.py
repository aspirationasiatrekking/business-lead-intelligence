from unittest.mock import MagicMock
from uuid import uuid4

from fastapi.testclient import TestClient

from src.lead_intelligence.api.app import create_app
from src.lead_intelligence.api.auth import require_user
from src.lead_intelligence.api.dependencies import get_session
from src.lead_intelligence.auth.service import Principal


def test_list_groups_default_page_includes_lookahead():
    session = MagicMock()
    session.execute.return_value.all.return_value = []
    app = create_app(engine_factory=MagicMock())
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[require_user] = lambda: Principal(
        uuid4(), "employee", "Employee", "employee", False
    )

    with TestClient(app) as client:
        response = client.get("/api/v1/lead-groups?limit=100&offset=0")

    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "limit": 100,
        "offset": 0,
        "has_more": False,
    }


def test_list_group_members_default_page_includes_lookahead():
    session = MagicMock()
    session.scalar.return_value = uuid4()
    session.scalars.return_value.all.return_value = []
    app = create_app(engine_factory=MagicMock())
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[require_user] = lambda: Principal(
        uuid4(), "employee", "Employee", "employee", False
    )

    with TestClient(app) as client:
        response = client.get(
            f"/api/v1/lead-groups/{uuid4()}/members?limit=100&offset=0"
        )

    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "limit": 100,
        "offset": 0,
        "has_more": False,
    }
