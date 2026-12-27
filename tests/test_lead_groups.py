import importlib.util
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations

from src.lead_intelligence.database.exceptions import (
    PersistenceConflictError,
    PersistenceValidationError,
)
from src.lead_intelligence.database.services.lead_groups import (
    LeadGroupService,
    normalize_group_name,
)


def test_normalize_group_name():
    assert normalize_group_name("  Europe   Trekking  ") == "europe trekking"
    with pytest.raises(PersistenceValidationError):
        normalize_group_name(" ")


def test_create_duplicate_group():
    session = MagicMock()
    session.scalar.return_value = uuid4()
    service = LeadGroupService(session)
    with pytest.raises(PersistenceConflictError):
        service.create("Europe Trekking", None, uuid4())


def test_membership_batch_size():
    session = MagicMock()
    session.scalar.side_effect = [object(), 0]
    service = LeadGroupService(session)
    with pytest.raises(PersistenceValidationError):
        service.add_members(uuid4(), [uuid4() for _ in range(101)])


def test_group_list_allows_one_lookahead_row():
    session = MagicMock()
    session.execute.return_value.all.return_value = []
    service = LeadGroupService(session)

    assert service.list(limit=101) == []
    session.execute.assert_called_once()

    with pytest.raises(PersistenceValidationError):
        service.list(limit=102)


def test_group_member_list_allows_one_lookahead_row():
    session = MagicMock()
    session.scalar.return_value = uuid4()
    session.scalars.return_value.all.return_value = []
    service = LeadGroupService(session)

    assert service.list_members(uuid4(), limit=101) == []
    session.scalars.assert_called_once()

    with pytest.raises(PersistenceValidationError):
        service.list_members(uuid4(), limit=102)


def test_lead_group_migration_offline_sql(monkeypatch):
    file = (
        Path(__file__).resolve().parents[1]
        / "migrations/versions/4a8c2d1e5f60_add_custom_lead_groups.py"
    )
    spec = importlib.util.spec_from_file_location("lead_group_revision", file)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    out = StringIO()
    context = MigrationContext.configure(
        dialect_name="postgresql",
        opts={"as_sql": True, "output_buffer": out},
    )
    monkeypatch.setattr(migration, "op", Operations(context))
    migration.upgrade()
    sql = out.getvalue()
    assert "CREATE TABLE lead_intelligence.lead_groups" in sql
    assert "CREATE TABLE lead_intelligence.lead_group_memberships" in sql
    assert "ON DELETE CASCADE" in sql
    assert "ENABLE ROW LEVEL SECURITY" in sql
    with pytest.raises(RuntimeError):
        migration.downgrade()
