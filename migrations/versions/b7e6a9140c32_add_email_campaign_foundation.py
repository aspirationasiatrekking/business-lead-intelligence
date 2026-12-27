"""Add persistent email campaign, recipient, template and suppression state."""

import sqlalchemy as sa
from alembic import op

revision = "b7e6a9140c32"
down_revision = "4a8c2d1e5f60"
branch_labels = None
depends_on = None
SCHEMA = "lead_intelligence"


def upgrade() -> None:
    op.create_table(
        "email_campaigns",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("status", sa.String(24), server_default="draft", nullable=False),
        sa.Column("subject_template", sa.Text()),
        sa.Column("body_text_template", sa.Text()),
        sa.Column("body_html_template", sa.Text()),
        sa.Column(
            "lawful_basis_confirmed",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("launch_confirmed_by", sa.Uuid()),
        sa.Column("launch_confirmed_at", sa.DateTime(timezone=True)),
        sa.Column("queued_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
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
        sa.CheckConstraint(
            "status IN ('draft', 'ready', 'queued', 'sending', 'paused', "
            "'cancelled', 'completed', 'failed')",
            name=op.f("ck_email_campaigns_campaign_status"),
        ),
        sa.CheckConstraint(
            "length(btrim(name)) BETWEEN 1 AND 120",
            name=op.f("ck_email_campaigns_name_length"),
        ),
        sa.CheckConstraint(
            "subject_template IS NULL OR length(subject_template) <= 998",
            name=op.f("ck_email_campaigns_subject_length"),
        ),
        sa.CheckConstraint(
            "body_text_template IS NULL OR length(body_text_template) <= 100000",
            name=op.f("ck_email_campaigns_body_text_length"),
        ),
        sa.CheckConstraint(
            "body_html_template IS NULL OR length(body_html_template) <= 100000",
            name=op.f("ck_email_campaigns_body_html_length"),
        ),
        sa.CheckConstraint(
            "launch_confirmed_at IS NULL OR launch_confirmed_by IS NOT NULL",
            name=op.f("ck_email_campaigns_launch_confirmation_owner"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('ready', 'queued', 'sending', 'completed') OR "
            "(lawful_basis_confirmed AND subject_template IS NOT NULL "
            "AND body_text_template IS NOT NULL)",
            name=op.f("ck_email_campaigns_ready_campaign_has_content_and_basis"),
        ),
        sa.CheckConstraint(
            "completed_at IS NULL OR completed_at >= created_at",
            name=op.f("ck_email_campaigns_completion_time_order"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            [f"{SCHEMA}.users.id"],
            name=op.f("fk_email_campaigns_created_by_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["launch_confirmed_by"],
            [f"{SCHEMA}.users.id"],
            name=op.f("fk_email_campaigns_launch_confirmed_by_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_email_campaigns")),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_email_campaigns_owner_created",
        "email_campaigns",
        ["created_by", "created_at"],
        schema=SCHEMA,
    )
    op.create_table(
        "email_templates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("normalized_name", sa.String(100), nullable=False),
        sa.Column("subject_template", sa.Text(), nullable=False),
        sa.Column("body_text_template", sa.Text(), nullable=False),
        sa.Column("body_html_template", sa.Text()),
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
        sa.CheckConstraint(
            "length(btrim(name)) BETWEEN 1 AND 100",
            name=op.f("ck_email_templates_name_length"),
        ),
        sa.CheckConstraint(
            "length(btrim(normalized_name)) BETWEEN 1 AND 100",
            name=op.f("ck_email_templates_normalized_name_length"),
        ),
        sa.CheckConstraint(
            "length(subject_template) BETWEEN 1 AND 998",
            name=op.f("ck_email_templates_subject_length"),
        ),
        sa.CheckConstraint(
            "length(body_text_template) BETWEEN 1 AND 100000",
            name=op.f("ck_email_templates_body_text_length"),
        ),
        sa.CheckConstraint(
            "body_html_template IS NULL OR length(body_html_template) <= 100000",
            name=op.f("ck_email_templates_body_html_length"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            [f"{SCHEMA}.users.id"],
            name=op.f("fk_email_templates_created_by_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_email_templates")),
        sa.UniqueConstraint(
            "created_by",
            "normalized_name",
            name=op.f("uq_email_templates_owner_name"),
        ),
        schema=SCHEMA,
    )
    op.create_table(
        "email_campaign_recipients",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("campaign_id", sa.Uuid(), nullable=False),
        sa.Column("source_business_id", sa.Uuid()),
        sa.Column("source_type", sa.String(16), nullable=False),
        sa.Column("business_name", sa.String(300), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("normalized_email", sa.String(320), nullable=False),
        sa.Column("country", sa.String(128)),
        sa.Column("city", sa.String(256)),
        sa.Column("website", sa.Text()),
        sa.Column("contact_person", sa.String(200)),
        sa.Column("status", sa.String(16), server_default="pending", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("claimed_at", sa.DateTime(timezone=True)),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("provider_message_id", sa.String(256)),
        sa.Column("idempotency_key", sa.String(64), nullable=False),
        sa.Column("unsubscribe_token_hash", sa.String(64)),
        sa.Column("last_error_code", sa.String(64)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'queued', 'sending', 'sent', 'failed', "
            "'uncertain', 'suppressed', 'excluded')",
            name=op.f("ck_email_campaign_recipients_recipient_status"),
        ),
        sa.CheckConstraint(
            "length(btrim(business_name)) BETWEEN 1 AND 300",
            name=op.f("ck_email_campaign_recipients_business_name_length"),
        ),
        sa.CheckConstraint(
            "length(btrim(email)) BETWEEN 3 AND 320",
            name=op.f("ck_email_campaign_recipients_email_length"),
        ),
        sa.CheckConstraint(
            "length(btrim(normalized_email)) BETWEEN 3 AND 320",
            name=op.f("ck_email_campaign_recipients_normalized_email_length"),
        ),
        sa.CheckConstraint(
            "source_type IN ('upload', 'bli')",
            name=op.f("ck_email_campaign_recipients_source_type"),
        ),
        sa.CheckConstraint(
            "(source_type = 'upload' AND source_business_id IS NULL) OR "
            "(source_type = 'bli' AND source_business_id IS NOT NULL)",
            name=op.f("ck_email_campaign_recipients_source_business_consistency"),
        ),
        sa.CheckConstraint(
            "attempts >= 0 AND attempts <= 10",
            name=op.f("ck_email_campaign_recipients_attempts_range"),
        ),
        sa.CheckConstraint(
            "idempotency_key ~ '^[0-9a-f]{64}$'",
            name=op.f("ck_email_campaign_recipients_idempotency_key_format"),
        ),
        sa.CheckConstraint(
            "unsubscribe_token_hash IS NULL OR "
            "unsubscribe_token_hash ~ '^[0-9a-f]{64}$'",
            name=op.f("ck_email_campaign_recipients_unsubscribe_token_hash_format"),
        ),
        sa.CheckConstraint(
            "last_error_code IS NULL OR length(last_error_code) <= 64",
            name=op.f("ck_email_campaign_recipients_error_code_length"),
        ),
        sa.CheckConstraint(
            "sent_at IS NULL OR status IN ('sent', 'uncertain')",
            name=op.f("ck_email_campaign_recipients_sent_time_status"),
        ),
        sa.ForeignKeyConstraint(
            ["campaign_id"],
            [f"{SCHEMA}.email_campaigns.id"],
            name=op.f("fk_email_campaign_recipients_campaign_id_email_campaigns"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_business_id"],
            [f"{SCHEMA}.businesses.id"],
            name=op.f("fk_email_campaign_recipients_source_business_id_businesses"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_email_campaign_recipients")),
        sa.UniqueConstraint(
            "campaign_id",
            "normalized_email",
            name=op.f("uq_email_campaign_recipient_identity"),
        ),
        sa.UniqueConstraint(
            "idempotency_key",
            name=op.f("uq_email_campaign_recipients_idempotency_key"),
        ),
        sa.UniqueConstraint(
            "unsubscribe_token_hash",
            name=op.f("uq_email_campaign_recipients_unsubscribe_token_hash"),
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_email_campaign_recipients_queue",
        "email_campaign_recipients",
        ["campaign_id", "status", "id"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_email_campaign_recipients_business",
        "email_campaign_recipients",
        ["source_business_id", "status"],
        schema=SCHEMA,
    )
    op.create_table(
        "email_suppressions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("normalized_email", sa.String(320), nullable=False),
        sa.Column("reason", sa.String(16), nullable=False),
        sa.Column("source_recipient_id", sa.Uuid()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "reason IN ('unsubscribe', 'bounce', 'complaint', 'manual')",
            name=op.f("ck_email_suppressions_suppression_reason"),
        ),
        sa.CheckConstraint(
            "length(btrim(normalized_email)) BETWEEN 3 AND 320",
            name=op.f("ck_email_suppressions_normalized_email_length"),
        ),
        sa.ForeignKeyConstraint(
            ["source_recipient_id"],
            [f"{SCHEMA}.email_campaign_recipients.id"],
            name=op.f(
                "fk_email_suppressions_source_recipient_id_email_campaign_recipients"
            ),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_email_suppressions")),
        sa.UniqueConstraint(
            "normalized_email",
            name=op.f("uq_email_suppressions_email"),
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_email_suppressions_created_at",
        "email_suppressions",
        ["created_at"],
        schema=SCHEMA,
    )
    op.create_table(
        "email_campaign_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("recipient_id", sa.Uuid(), nullable=False),
        sa.Column("provider_name", sa.String(64), nullable=False),
        sa.Column("provider_event_id", sa.String(256)),
        sa.Column("event_type", sa.String(16), nullable=False),
        sa.Column("provider_message_id", sa.String(256)),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "event_type IN ('sent', 'delivered', 'bounced', 'complaint', "
            "'unsubscribed', 'failed')",
            name=op.f("ck_email_campaign_events_event_type"),
        ),
        sa.CheckConstraint(
            "length(btrim(provider_name)) BETWEEN 1 AND 64",
            name=op.f("ck_email_campaign_events_provider_name_length"),
        ),
        sa.ForeignKeyConstraint(
            ["recipient_id"],
            [f"{SCHEMA}.email_campaign_recipients.id"],
            name=op.f(
                "fk_email_campaign_events_recipient_id_email_campaign_recipients"
            ),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_email_campaign_events")),
        sa.UniqueConstraint(
            "provider_name",
            "provider_event_id",
            name=op.f("uq_email_campaign_events_provider_id"),
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_email_campaign_events_recipient_created",
        "email_campaign_events",
        ["recipient_id", "created_at"],
        schema=SCHEMA,
    )

    tables = (
        "email_campaigns",
        "email_templates",
        "email_campaign_recipients",
        "email_suppressions",
        "email_campaign_events",
    )
    for table in tables:
        relation = f"{SCHEMA}.{table}"
        op.execute(
            f"REVOKE ALL PRIVILEGES ON TABLE {relation} "
            "FROM PUBLIC, anon, authenticated, service_role, bli_app"
        )
        op.execute(f"ALTER TABLE {relation} ENABLE ROW LEVEL SECURITY")
        for action, policy in (
            ("SELECT", "select"),
            ("INSERT", "insert"),
            ("UPDATE", "update"),
            ("DELETE", "delete"),
        ):
            clause = "USING (true)"
            if action == "INSERT":
                clause = "WITH CHECK (true)"
            elif action == "UPDATE":
                clause = "USING (true) WITH CHECK (true)"
            op.execute(
                f"CREATE POLICY bli_app_{policy} ON {relation} "
                f"FOR {action} TO bli_app {clause}"
            )
        op.execute(
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {relation} TO bli_app"
        )


def downgrade() -> None:
    raise RuntimeError(
        "Email campaign downgrade requires a reviewed data-retention plan"
    )
