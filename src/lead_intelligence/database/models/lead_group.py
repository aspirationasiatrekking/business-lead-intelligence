from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.lead_intelligence.database.base import Base
from src.lead_intelligence.database.models.common import (
    TimestampMixin,
    UUIDMixin,
)


class LeadGroupRecord(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "lead_groups"
    __table_args__ = (
        UniqueConstraint("normalized_name", name="uq_lead_groups_normalized_name"),
        CheckConstraint(
            "length(btrim(name)) BETWEEN 1 AND 100", name="group_name_length"
        ),
        CheckConstraint(
            "length(btrim(normalized_name)) BETWEEN 1 AND 100",
            name="group_normalized_name_length",
        ),
        CheckConstraint(
            "description IS NULL OR length(description) <= 1000",
            name="group_description_length",
        ),
    )

    name: Mapped[str] = mapped_column(String(100), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    memberships: Mapped[list["LeadGroupMembershipRecord"]] = relationship(
        back_populates="group",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
    )


class LeadGroupMembershipRecord(UUIDMixin, Base):
    __tablename__ = "lead_group_memberships"
    __table_args__ = (
        UniqueConstraint(
            "group_id",
            "business_id",
            name="uq_lead_group_memberships_identity",
        ),
        Index(
            "ix_lead_group_memberships_business_group",
            "business_id",
            "group_id",
        ),
    )

    group_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("lead_groups.id", ondelete="CASCADE"),
        nullable=False,
    )
    business_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("businesses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    group: Mapped[LeadGroupRecord] = relationship(
        back_populates="memberships",
        lazy="raise",
    )
