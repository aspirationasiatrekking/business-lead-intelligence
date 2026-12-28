"""Allow business searches scoped to a country without a city."""

import sqlalchemy as sa
from alembic import op

revision = "e14f7b26c9a1"
down_revision = "b7e6a9140c32"
branch_labels = None
depends_on = None
SCHEMA = "lead_intelligence"


def upgrade() -> None:
    op.drop_constraint(
        op.f("ck_search_queries_city_length"),
        "search_queries",
        type_="check",
        schema=SCHEMA,
    )
    op.create_check_constraint(
        op.f("ck_search_queries_city_length"),
        "search_queries",
        "length(btrim(city)) BETWEEN 0 AND 100",
        schema=SCHEMA,
    )
    op.drop_constraint(
        op.f("ck_search_queries_nonempty_normalized_city"),
        "search_queries",
        type_="check",
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.execute(
        sa.text("LOCK TABLE lead_intelligence.search_queries IN ACCESS EXCLUSIVE MODE")
    )
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1
                    FROM lead_intelligence.search_queries
                    WHERE length(btrim(city)) = 0
                       OR length(btrim(city_normalized)) = 0
                ) THEN
                    RAISE EXCEPTION
                        'Cannot downgrade while country-only searches exist.';
                END IF;
            END
            $$;
            """
        )
    )
    op.drop_constraint(
        op.f("ck_search_queries_city_length"),
        "search_queries",
        type_="check",
        schema=SCHEMA,
    )
    op.create_check_constraint(
        op.f("ck_search_queries_city_length"),
        "search_queries",
        "length(btrim(city)) BETWEEN 1 AND 100",
        schema=SCHEMA,
    )
    op.create_check_constraint(
        op.f("ck_search_queries_nonempty_normalized_city"),
        "search_queries",
        "length(btrim(city_normalized)) > 0",
        schema=SCHEMA,
    )
