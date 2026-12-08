"""Add directory search signatures without changing existing search history."""

import sqlalchemy as sa
from alembic import op

revision = "c54e7b8f1d02"
down_revision = "7b09e41d6a23"
branch_labels = None
depends_on = None
SCHEMA = "lead_intelligence"
TABLE = "search_queries"
LOCATION_COLUMNS = (
    "country_code",
    "city",
    "city_normalized",
    "query",
    "query_normalized",
)


def upgrade() -> None:
    # Existing rows and old business-search writers receive the legacy type.
    op.add_column(
        TABLE,
        sa.Column(
            "discovery_type",
            sa.String(32),
            server_default=sa.text("'business_search'"),
            nullable=False,
        ),
        schema=SCHEMA,
    )
    op.add_column(TABLE, sa.Column("directory_url", sa.Text()), schema=SCHEMA)
    for column in LOCATION_COLUMNS:
        op.alter_column(TABLE, column, nullable=True, schema=SCHEMA)
    # Legacy checks remain in place. Explicit IS NULL/IS NOT NULL guards
    # prevent PostgreSQL's three-valued CHECK semantics from allowing mixed rows.
    op.create_check_constraint(
        op.f("ck_search_queries_discovery_shape"),
        TABLE,
        "(discovery_type = 'business_search' AND directory_url IS NULL "
        "AND country_code IS NOT NULL AND city IS NOT NULL "
        "AND city_normalized IS NOT NULL AND query IS NOT NULL "
        "AND query_normalized IS NOT NULL) OR "
        "(discovery_type = 'website_directory' AND directory_url IS NOT NULL "
        "AND country_code IS NULL AND city IS NULL "
        "AND city_normalized IS NULL AND query IS NULL "
        "AND query_normalized IS NULL)",
        schema=SCHEMA,
    )
    op.create_check_constraint(
        op.f("ck_search_queries_directory_url_format"),
        TABLE,
        "directory_url IS NULL OR (octet_length(directory_url) BETWEEN 9 AND 2048 "
        "AND directory_url = btrim(directory_url) "
        "AND directory_url LIKE 'https://%' "
        "AND directory_url !~ '[[:space:][:cntrl:]]')",
        schema=SCHEMA,
    )
    # NULL values are distinct under ordinary PostgreSQL UNIQUE constraints.
    # Legacy rows therefore do not conflict with one another.
    op.create_unique_constraint(
        "uq_search_queries_directory_url",
        TABLE,
        ["directory_url"],
        schema=SCHEMA,
    )


def downgrade() -> None:
    # Do not discard directory history or invent missing search locations.
    op.execute(f"LOCK TABLE {SCHEMA}.{TABLE} IN ACCESS EXCLUSIVE MODE")
    op.execute(
        f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM {SCHEMA}.{TABLE} "
        "WHERE discovery_type <> 'business_search') THEN "
        "RAISE EXCEPTION 'Directory history exists; reviewed restore required'; "
        "END IF; END $$"
    )
    op.drop_constraint(
        "uq_search_queries_directory_url", TABLE, type_="unique", schema=SCHEMA
    )
    for name in ("directory_url_format", "discovery_shape"):
        op.drop_constraint(
            op.f(f"ck_search_queries_{name}"), TABLE, type_="check", schema=SCHEMA
        )
    for column in LOCATION_COLUMNS:
        op.alter_column(TABLE, column, nullable=False, schema=SCHEMA)
    op.drop_column(TABLE, "directory_url", schema=SCHEMA)
    op.drop_column(TABLE, "discovery_type", schema=SCHEMA)
