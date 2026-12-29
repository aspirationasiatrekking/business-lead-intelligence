"""Add sender identity and extra recipient personalization fields."""

import sqlalchemy as sa
from alembic import op

revision = "f3a1c8e2d904"
down_revision = "e14f7b26c9a1"
branch_labels = None
depends_on = None
SCHEMA = "lead_intelligence"


def upgrade() -> None:
    op.add_column(
        "email_campaigns",
        sa.Column("sender_name", sa.String(120), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "email_campaigns",
        sa.Column("sender_email", sa.String(320), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "email_campaigns",
        sa.Column("reply_to_email", sa.String(320), nullable=True),
        schema=SCHEMA,
    )
    op.create_check_constraint(
        op.f("ck_email_campaigns_sender_name_length"),
        "email_campaigns",
        "sender_name IS NULL OR length(btrim(sender_name)) BETWEEN 1 AND 120",
        schema=SCHEMA,
    )
    op.create_check_constraint(
        op.f("ck_email_campaigns_sender_email_length"),
        "email_campaigns",
        "sender_email IS NULL OR length(btrim(sender_email)) BETWEEN 3 AND 320",
        schema=SCHEMA,
    )
    op.create_check_constraint(
        op.f("ck_email_campaigns_reply_to_email_length"),
        "email_campaigns",
        "reply_to_email IS NULL OR length(btrim(reply_to_email)) BETWEEN 3 AND 320",
        schema=SCHEMA,
    )

    op.add_column(
        "email_campaign_recipients",
        sa.Column("address", sa.Text(), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "email_campaign_recipients",
        sa.Column("category", sa.String(256), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "email_campaign_recipients",
        sa.Column("phone", sa.String(128), nullable=True),
        schema=SCHEMA,
    )
    op.create_check_constraint(
        op.f("ck_email_campaign_recipients_category_length"),
        "email_campaign_recipients",
        "category IS NULL OR length(category) <= 256",
        schema=SCHEMA,
    )
    op.create_check_constraint(
        op.f("ck_email_campaign_recipients_phone_length"),
        "email_campaign_recipients",
        "phone IS NULL OR length(phone) <= 128",
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_email_campaign_recipients_phone_length"),
        "email_campaign_recipients",
        type_="check",
        schema=SCHEMA,
    )
    op.drop_constraint(
        op.f("ck_email_campaign_recipients_category_length"),
        "email_campaign_recipients",
        type_="check",
        schema=SCHEMA,
    )
    op.drop_column("email_campaign_recipients", "phone", schema=SCHEMA)
    op.drop_column("email_campaign_recipients", "category", schema=SCHEMA)
    op.drop_column("email_campaign_recipients", "address", schema=SCHEMA)

    op.drop_constraint(
        op.f("ck_email_campaigns_reply_to_email_length"),
        "email_campaigns",
        type_="check",
        schema=SCHEMA,
    )
    op.drop_constraint(
        op.f("ck_email_campaigns_sender_email_length"),
        "email_campaigns",
        type_="check",
        schema=SCHEMA,
    )
    op.drop_constraint(
        op.f("ck_email_campaigns_sender_name_length"),
        "email_campaigns",
        type_="check",
        schema=SCHEMA,
    )
    op.drop_column("email_campaigns", "reply_to_email", schema=SCHEMA)
    op.drop_column("email_campaigns", "sender_email", schema=SCHEMA)
    op.drop_column("email_campaigns", "sender_name", schema=SCHEMA)
