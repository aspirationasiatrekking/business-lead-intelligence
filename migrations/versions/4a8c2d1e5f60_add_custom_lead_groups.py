"""Add shared custom lead groups and canonical business memberships."""

import sqlalchemy as sa
from alembic import op

revision = "4a8c2d1e5f60"
down_revision = "c54e7b8f1d02"
branch_labels = None
depends_on = None
SCHEMA = "lead_intelligence"


def upgrade() -> None:
    op.create_table(
        "lead_groups",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("normalized_name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lead_groups")),
        sa.UniqueConstraint(
            "normalized_name", name=op.f("uq_lead_groups_normalized_name")
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            [f"{SCHEMA}.users.id"],
            name=op.f("fk_lead_groups_created_by_users"),
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "length(btrim(name)) BETWEEN 1 AND 100",
            name=op.f("ck_lead_groups_group_name_length"),
        ),
        sa.CheckConstraint(
            "length(btrim(normalized_name)) BETWEEN 1 AND 100",
            name=op.f("ck_lead_groups_group_normalized_name_length"),
        ),
        sa.CheckConstraint(
            "description IS NULL OR length(description) <= 1000",
            name=op.f("ck_lead_groups_group_description_length"),
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_lead_intelligence_lead_groups_created_by",
        "lead_groups",
        ["created_by"],
        schema=SCHEMA,
    )
    op.create_table(
        "lead_group_memberships",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lead_group_memberships")),
        sa.UniqueConstraint(
            "group_id",
            "business_id",
            name=op.f("uq_lead_group_memberships_identity"),
        ),
        sa.ForeignKeyConstraint(
            ["group_id"],
            [f"{SCHEMA}.lead_groups.id"],
            name=op.f("fk_lead_group_memberships_group_id_lead_groups"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["business_id"],
            [f"{SCHEMA}.businesses.id"],
            name=op.f("fk_lead_group_memberships_business_id_businesses"),
            ondelete="CASCADE",
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_lead_intelligence_lead_group_memberships_business_id",
        "lead_group_memberships",
        ["business_id"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_lead_group_memberships_business_group",
        "lead_group_memberships",
        ["business_id", "group_id"],
        schema=SCHEMA,
    )
    for table in ("lead_groups", "lead_group_memberships"):
        relation = f"{SCHEMA}.{table}"
        op.execute(
            f"REVOKE ALL PRIVILEGES ON TABLE {relation} "
            "FROM PUBLIC, anon, authenticated, service_role, bli_app"
        )
        op.execute(f"ALTER TABLE {relation} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {relation} TO bli_app"
        )
        op.execute(
            f"CREATE POLICY bli_app_select ON {relation} "
            "FOR SELECT TO bli_app USING (true)"
        )
        op.execute(
            f"CREATE POLICY bli_app_insert ON {relation} "
            "FOR INSERT TO bli_app WITH CHECK (true)"
        )
        op.execute(
            f"CREATE POLICY bli_app_update ON {relation} "
            "FOR UPDATE TO bli_app USING (true) WITH CHECK (true)"
        )
        op.execute(
            f"CREATE POLICY bli_app_delete ON {relation} "
            "FOR DELETE TO bli_app USING (true)"
        )


def downgrade() -> None:
    raise RuntimeError("Lead group downgrade requires a reviewed restore plan")
