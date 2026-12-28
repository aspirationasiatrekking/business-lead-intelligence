"""Offline checks for the additive country-only search migration."""

import importlib.util
from io import StringIO
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from src.lead_intelligence.database.models import SearchQueryRecord

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "e14f7b26c9a1_allow_country_only_searches.py"
)


def migration_sql(direction: str) -> str:
    spec = importlib.util.spec_from_file_location("country_only_migration", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.down_revision == "b7e6a9140c32"
    output = StringIO()
    context = MigrationContext.configure(
        dialect_name="postgresql",
        opts={"as_sql": True, "output_buffer": output},
    )
    with Operations.context(context):
        getattr(module, direction)()
    return output.getvalue()


def test_search_schema_allows_empty_city_and_normalized_signature():
    sql = str(
        CreateTable(SearchQueryRecord.__table__).compile(dialect=postgresql.dialect())
    )
    assert "length(btrim(city)) BETWEEN 0 AND 100" in sql
    assert "ck_search_queries_nonempty_normalized_city" not in sql


def test_upgrade_allows_country_only_rows_without_rewriting_history():
    sql = migration_sql("upgrade")
    assert "DROP CONSTRAINT ck_search_queries_city_length" in sql
    assert "length(btrim(city)) BETWEEN 0 AND 100" in sql
    assert "DROP CONSTRAINT ck_search_queries_nonempty_normalized_city" in sql
    assert "DELETE FROM" not in sql
    assert "UPDATE " not in sql


def test_downgrade_refuses_to_remove_constraints_with_country_only_rows():
    sql = migration_sql("downgrade")
    assert sql.index("LOCK TABLE") < sql.index("RAISE EXCEPTION")
    assert sql.index("RAISE EXCEPTION") < sql.index("DROP CONSTRAINT")
    assert "Cannot downgrade while country-only searches exist." in sql
    assert "length(btrim(city)) BETWEEN 1 AND 100" in sql
