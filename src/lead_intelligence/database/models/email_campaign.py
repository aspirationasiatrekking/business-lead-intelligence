from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.lead_intelligence.database.base import Base
from src.lead_intelligence.database.models.common import TimestampMixin, UUIDMixin


class EmailCampaignRecord(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "email_campaigns"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'ready', 'queued', 'sending', 'paused', "
            "'cancelled', 'completed', 'failed')",
            name="campaign_status",
        ),
        CheckConstraint("length(btrim(name)) BETWEEN 1 AND 120", name="name_length"),
        CheckConstraint(
            "subject_template IS NULL OR length(subject_template) <= 998",
            name="subject_length",
        ),
        CheckConstraint(
            "body_text_template IS NULL OR length(body_text_template) <= 100000",
            name="body_text_length",
        ),
        CheckConstraint(
            "body_html_template IS NULL OR length(body_html_template) <= 100000",
            name="body_html_length",
        ),
        CheckConstraint(
            "launch_confirmed_at IS NULL OR launch_confirmed_by IS NOT NULL",
            name="launch_confirmation_owner",
        ),
        CheckConstraint(
            "status NOT IN ('ready', 'queued', 'sending', 'completed') OR "
            "(lawful_basis_confirmed AND subject_template IS NOT NULL "
            "AND body_text_template IS NOT NULL)",
            name="ready_campaign_has_content_and_basis",
        ),
        CheckConstraint(
            "completed_at IS NULL OR completed_at >= created_at",
            name="completion_time_order",
        ),
        CheckConstraint(
            "sender_name IS NULL OR length(btrim(sender_name)) BETWEEN 1 AND 120",
            name="sender_name_length",
        ),
        CheckConstraint(
            "sender_email IS NULL OR length(btrim(sender_email)) BETWEEN 3 AND 320",
            name="sender_email_length",
        ),
        CheckConstraint(
            "reply_to_email IS NULL OR length(btrim(reply_to_email)) BETWEEN 3 AND 320",
            name="reply_to_email_length",
        ),
        Index("ix_email_campaigns_owner_created", "created_by", "created_at"),
    )

    created_by: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    sender_name: Mapped[str | None] = mapped_column(String(120))
    sender_email: Mapped[str | None] = mapped_column(String(320))
    reply_to_email: Mapped[str | None] = mapped_column(String(320))
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="draft", server_default="draft"
    )
    subject_template: Mapped[str | None] = mapped_column(Text)
    body_text_template: Mapped[str | None] = mapped_column(Text)
    body_html_template: Mapped[str | None] = mapped_column(Text)
    lawful_basis_confirmed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    launch_confirmed_by: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    launch_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recipients: Mapped[list["EmailCampaignRecipientRecord"]] = relationship(
        back_populates="campaign",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
    )


class EmailTemplateRecord(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "email_templates"
    __table_args__ = (
        UniqueConstraint(
            "created_by",
            "normalized_name",
            name="uq_email_templates_owner_name",
        ),
        CheckConstraint("length(btrim(name)) BETWEEN 1 AND 100", name="name_length"),
        CheckConstraint(
            "length(btrim(normalized_name)) BETWEEN 1 AND 100",
            name="normalized_name_length",
        ),
        CheckConstraint(
            "length(subject_template) BETWEEN 1 AND 998", name="subject_length"
        ),
        CheckConstraint(
            "length(body_text_template) BETWEEN 1 AND 100000",
            name="body_text_length",
        ),
        CheckConstraint(
            "body_html_template IS NULL OR length(body_html_template) <= 100000",
            name="body_html_length",
        ),
    )

    created_by: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(100), nullable=False)
    subject_template: Mapped[str] = mapped_column(Text, nullable=False)
    body_text_template: Mapped[str] = mapped_column(Text, nullable=False)
    body_html_template: Mapped[str | None] = mapped_column(Text)


class EmailCampaignRecipientRecord(UUIDMixin, Base):
    __tablename__ = "email_campaign_recipients"
    __table_args__ = (
        UniqueConstraint(
            "campaign_id",
            "normalized_email",
            name="uq_email_campaign_recipient_identity",
        ),
        CheckConstraint(
            "status IN ('pending', 'queued', 'sending', 'sent', 'failed', "
            "'uncertain', 'suppressed', 'excluded')",
            name="recipient_status",
        ),
        CheckConstraint(
            "length(btrim(business_name)) BETWEEN 1 AND 300",
            name="business_name_length",
        ),
        CheckConstraint("length(btrim(email)) BETWEEN 3 AND 320", name="email_length"),
        CheckConstraint(
            "length(btrim(normalized_email)) BETWEEN 3 AND 320",
            name="normalized_email_length",
        ),
        CheckConstraint(
            "source_type IN ('upload', 'bli')",
            name="source_type",
        ),
        CheckConstraint(
            "(source_type = 'upload' AND source_business_id IS NULL) OR "
            "(source_type = 'bli' AND source_business_id IS NOT NULL)",
            name="source_business_consistency",
        ),
        CheckConstraint("attempts >= 0 AND attempts <= 10", name="attempts_range"),
        CheckConstraint(
            "idempotency_key ~ '^[0-9a-f]{64}$'",
            name="idempotency_key_format",
        ),
        CheckConstraint(
            "unsubscribe_token_hash IS NULL OR "
            "unsubscribe_token_hash ~ '^[0-9a-f]{64}$'",
            name="unsubscribe_token_hash_format",
        ),
        CheckConstraint(
            "last_error_code IS NULL OR length(last_error_code) <= 64",
            name="error_code_length",
        ),
        CheckConstraint(
            "sent_at IS NULL OR status IN ('sent', 'uncertain')",
            name="sent_time_status",
        ),
        CheckConstraint(
            "category IS NULL OR length(category) <= 256",
            name="category_length",
        ),
        CheckConstraint(
            "phone IS NULL OR length(phone) <= 128",
            name="phone_length",
        ),
        Index("ix_email_campaign_recipients_queue", "campaign_id", "status", "id"),
        Index("ix_email_campaign_recipients_business", "source_business_id", "status"),
    )

    campaign_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("email_campaigns.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_business_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("businesses.id", ondelete="SET NULL")
    )
    source_type: Mapped[str] = mapped_column(String(16), nullable=False)
    business_name: Mapped[str] = mapped_column(String(300), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    normalized_email: Mapped[str] = mapped_column(String(320), nullable=False)
    country: Mapped[str | None] = mapped_column(String(128))
    city: Mapped[str | None] = mapped_column(String(256))
    website: Mapped[str | None] = mapped_column(Text)
    contact_person: Mapped[str | None] = mapped_column(String(200))
    address: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(256))
    phone: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default="pending"
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provider_message_id: Mapped[str | None] = mapped_column(String(256))
    idempotency_key: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True
    )
    unsubscribe_token_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    last_error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    campaign: Mapped[EmailCampaignRecord] = relationship(
        back_populates="recipients", lazy="raise"
    )
    events: Mapped[list["EmailCampaignEventRecord"]] = relationship(
        back_populates="recipient",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
    )


class EmailSuppressionRecord(UUIDMixin, Base):
    __tablename__ = "email_suppressions"
    __table_args__ = (
        UniqueConstraint("normalized_email", name="uq_email_suppressions_email"),
        CheckConstraint(
            "reason IN ('unsubscribe', 'bounce', 'complaint', 'manual')",
            name="suppression_reason",
        ),
        CheckConstraint(
            "length(btrim(normalized_email)) BETWEEN 3 AND 320",
            name="normalized_email_length",
        ),
        Index("ix_email_suppressions_created_at", "created_at"),
    )

    normalized_email: Mapped[str] = mapped_column(String(320), nullable=False)
    reason: Mapped[str] = mapped_column(String(16), nullable=False)
    source_recipient_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("email_campaign_recipients.id", ondelete="SET NULL"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class EmailCampaignEventRecord(UUIDMixin, Base):
    __tablename__ = "email_campaign_events"
    __table_args__ = (
        UniqueConstraint(
            "provider_name",
            "provider_event_id",
            name="uq_email_campaign_events_provider_id",
        ),
        CheckConstraint(
            "event_type IN ('sent', 'delivered', 'bounced', 'complaint', "
            "'unsubscribed', 'failed')",
            name="event_type",
        ),
        CheckConstraint(
            "length(btrim(provider_name)) BETWEEN 1 AND 64",
            name="provider_name_length",
        ),
        Index(
            "ix_email_campaign_events_recipient_created", "recipient_id", "created_at"
        ),
    )

    recipient_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("email_campaign_recipients.id", ondelete="CASCADE"),
        nullable=False,
    )
    provider_name: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_event_id: Mapped[str | None] = mapped_column(String(256))
    event_type: Mapped[str] = mapped_column(String(16), nullable=False)
    provider_message_id: Mapped[str | None] = mapped_column(String(256))
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    recipient: Mapped[EmailCampaignRecipientRecord] = relationship(
        back_populates="events", lazy="raise"
    )
