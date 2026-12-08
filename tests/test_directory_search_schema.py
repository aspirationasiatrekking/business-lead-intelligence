"""Offline checks for the additive directory signature migration."""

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
    / "c54e7b8f1d02_add_directory_search_signatures.py"
)


def migration_sql(direction: str) -> str:
    spec = importlib.util.spec_from_file_location("directory_migration", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.down_revision == "7b09e41d6a23"
    output = StringIO()
    context = MigrationContext.configure(
        dialect_name="postgresql",
        opts={"as_sql": True, "output_buffer": output},
    )
    with Operations.context(context):
        getattr(module, direction)()
    return output.getvalue()


def test_directory_schema_columns():
    columns = SearchQueryRecord.__table__.c
    assert not columns.discovery_type.nullable
    assert columns.discovery_type.server_default is not None
    for name in (
        "directory_url",
        "country_code",
        "city",
        "city_normalized",
        "query",
        "query_normalized",
    ):
        assert columns[name].nullable


def test_directory_schema_constraints():
    ddl = str(
        CreateTable(SearchQueryRecord.__table__).compile(dialect=postgresql.dialect())
    )
    for name in (
        "uq_search_queries_signature",
        "uq_search_queries_directory_url",
        "ck_search_queries_discovery_shape",
        "ck_search_queries_directory_url_format",
    ):
        assert name in ddl
    assert "'business_search'" in ddl
    assert "'website_directory'" in ddl


def test_upgrade_sql_preserves_existing_rows():
    sql = migration_sql("upgrade")
    assert "DEFAULT 'business_search' NOT NULL" in sql
    assert sql.count("DROP NOT NULL") == 5
    assert "uq_search_queries_directory_url" in sql
    assert "ck_search_queries_discovery_shape" in sql
    assert "DROP TABLE" not in sql
    assert "DELETE FROM" not in sql
    assert "DISABLE ROW LEVEL SECURITY" not in sql


def test_downgrade_sql_guards_directory_history():
    sql = migration_sql("downgrade")
    assert sql.index("LOCK TABLE") < sql.index("RAISE EXCEPTION")
    assert sql.index("RAISE EXCEPTION") < sql.index("DROP CONSTRAINT")
    assert sql.count("SET NOT NULL") == 5
    assert "DELETE FROM" not in sql
