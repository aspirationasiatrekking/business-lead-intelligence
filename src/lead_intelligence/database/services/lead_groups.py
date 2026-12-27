from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, selectinload

from src.lead_intelligence.database.exceptions import (
    PersistenceConflictError,
    PersistenceValidationError,
    RecordNotFoundError,
)
from src.lead_intelligence.database.mappers.business import complete_record_to_business
from src.lead_intelligence.database.models import (
    BusinessContactRecord,
    BusinessRecord,
    LeadGroupMembershipRecord,
    LeadGroupRecord,
)
from src.lead_intelligence.exporters.csv_exporter import export_businesses_to_csv
from src.lead_intelligence.exporters.excel_exporter import export_businesses_to_excel

MAX_GROUP_SIZE = 10_000
MAX_MEMBERSHIP_BATCH = 100
MAX_GROUP_PAGE_SIZE = 100
_MAX_GROUP_LOOKAHEAD = MAX_GROUP_PAGE_SIZE + 1


def normalize_group_name(name: str) -> str:
    if not isinstance(name, str):
        raise PersistenceValidationError("Group name is required.")
    normalized = " ".join(name.split()).casefold()
    if not 1 <= len(normalized) <= 100:
        raise PersistenceValidationError(
            "Group name must be between 1 and 100 characters."
        )
    return normalized


def validate_description(description: str | None) -> str | None:
    if description is None:
        return None
    if not isinstance(description, str) or len(description) > 1000:
        raise PersistenceValidationError("Description must be at most 1000 characters.")
    return description.strip() or None


class LeadGroupService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list(
        self, limit: int = 100, offset: int = 0
    ) -> list[tuple[LeadGroupRecord, int]]:
        if not 1 <= limit <= _MAX_GROUP_LOOKAHEAD or not 0 <= offset <= 2_147_483_647:
            raise PersistenceValidationError("Invalid pagination.")
        count = (
            select(
                LeadGroupMembershipRecord.group_id,
                func.count(LeadGroupMembershipRecord.business_id).label(
                    "business_count"
                ),
            )
            .group_by(LeadGroupMembershipRecord.group_id)
            .subquery()
        )
        statement = (
            select(LeadGroupRecord, func.coalesce(count.c.business_count, 0))
            .outerjoin(count, count.c.group_id == LeadGroupRecord.id)
            .order_by(LeadGroupRecord.created_at, LeadGroupRecord.id)
            .limit(limit)
            .offset(offset)
        )
        return list(self.session.execute(statement).all())

    def create(
        self, name: str, description: str | None, created_by: UUID
    ) -> LeadGroupRecord:
        normalized = normalize_group_name(name)
        existing = self.session.scalar(
            select(LeadGroupRecord.id).where(
                LeadGroupRecord.normalized_name == normalized
            )
        )
        if existing is not None:
            raise PersistenceConflictError(
                "A lead group with that name already exists."
            )
        group = LeadGroupRecord(
            name=" ".join(name.split()),
            normalized_name=normalized,
            description=validate_description(description),
            created_by=created_by,
        )
        self.session.add(group)
        self.session.flush()
        return group

    def get(self, group_id: UUID) -> LeadGroupRecord:
        group = self.session.scalar(
            select(LeadGroupRecord)
            .where(LeadGroupRecord.id == group_id)
            .options(selectinload(LeadGroupRecord.memberships))
        )
        if group is None:
            raise RecordNotFoundError("Lead group not found.")
        return group

    def update(
        self,
        group_id: UUID,
        *,
        name: str | None = None,
        description: str | None = None,
    ) -> LeadGroupRecord:
        group = self.session.scalar(
            select(LeadGroupRecord).where(LeadGroupRecord.id == group_id)
        )
        if group is None:
            raise RecordNotFoundError("Lead group not found.")
        if name is not None:
            normalized = normalize_group_name(name)
            existing = self.session.scalar(
                select(LeadGroupRecord.id).where(
                    LeadGroupRecord.normalized_name == normalized,
                    LeadGroupRecord.id != group_id,
                )
            )
            if existing is not None:
                raise PersistenceConflictError(
                    "A lead group with that name already exists."
                )
            group.name = " ".join(name.split())
            group.normalized_name = normalized
        if description is not None:
            group.description = validate_description(description)
        self.session.flush()
        return group

    def clear_description(self, group_id: UUID) -> LeadGroupRecord:
        group = self.session.scalar(
            select(LeadGroupRecord).where(LeadGroupRecord.id == group_id)
        )
        if group is None:
            raise RecordNotFoundError("Lead group not found.")
        group.description = None
        self.session.flush()
        return group

    def delete(self, group_id: UUID) -> None:
        group = self.session.scalar(
            select(LeadGroupRecord).where(LeadGroupRecord.id == group_id)
        )
        if group is None:
            raise RecordNotFoundError("Lead group not found.")
        self.session.delete(group)
        self.session.flush()

    def add_members(self, group_id: UUID, business_ids: Iterable[UUID]) -> int:
        group = self.session.scalar(
            select(LeadGroupRecord).where(LeadGroupRecord.id == group_id)
        )
        if group is None:
            raise RecordNotFoundError("Lead group not found.")
        ids = list(dict.fromkeys(business_ids))
        if not 1 <= len(ids) <= MAX_MEMBERSHIP_BATCH:
            raise PersistenceValidationError(
                "Membership batch must contain between 1 and 100 businesses."
            )
        current_count = self.session.scalar(
            select(func.count())
            .select_from(LeadGroupMembershipRecord)
            .where(LeadGroupMembershipRecord.group_id == group_id)
        )
        if current_count + len(ids) > MAX_GROUP_SIZE:
            raise PersistenceValidationError("Lead group exceeds maximum size.")
        existing_ids = set(
            self.session.scalars(
                select(BusinessRecord.id).where(BusinessRecord.id.in_(ids))
            ).all()
        )
        missing = [str(value) for value in ids if value not in existing_ids]
        if missing:
            raise RecordNotFoundError("One or more businesses do not exist.")
        existing_memberships = set(
            self.session.scalars(
                select(LeadGroupMembershipRecord.business_id).where(
                    LeadGroupMembershipRecord.group_id == group_id,
                    LeadGroupMembershipRecord.business_id.in_(ids),
                )
            ).all()
        )
        added = 0
        for business_id in ids:
            if business_id in existing_memberships:
                continue
            self.session.add(
                LeadGroupMembershipRecord(
                    group_id=group_id,
                    business_id=business_id,
                )
            )
            added += 1
        self.session.flush()
        return added

    def remove_members(self, group_id: UUID, business_ids: Iterable[UUID]) -> int:
        group = self.session.scalar(
            select(LeadGroupRecord).where(LeadGroupRecord.id == group_id)
        )
        if group is None:
            raise RecordNotFoundError("Lead group not found.")
        ids = list(dict.fromkeys(business_ids))
        if not 1 <= len(ids) <= MAX_MEMBERSHIP_BATCH:
            raise PersistenceValidationError(
                "Membership batch must contain between 1 and 100 businesses."
            )
        result = self.session.execute(
            delete(LeadGroupMembershipRecord).where(
                LeadGroupMembershipRecord.group_id == group_id,
                LeadGroupMembershipRecord.business_id.in_(ids),
            )
        )
        self.session.flush()
        return result.rowcount

    def list_members(
        self, group_id: UUID, *, limit: int = 100, offset: int = 0
    ) -> list[BusinessRecord]:
        if (
            self.session.scalar(
                select(LeadGroupRecord.id).where(LeadGroupRecord.id == group_id)
            )
            is None
        ):
            raise RecordNotFoundError("Lead group not found.")
        if not 1 <= limit <= _MAX_GROUP_LOOKAHEAD or not 0 <= offset <= 2_147_483_647:
            raise PersistenceValidationError("Invalid pagination.")
        statement = (
            select(BusinessRecord)
            .join(
                LeadGroupMembershipRecord,
                LeadGroupMembershipRecord.business_id == BusinessRecord.id,
            )
            .where(LeadGroupMembershipRecord.group_id == group_id)
            .options(
                selectinload(BusinessRecord.contacts).selectinload(
                    BusinessContactRecord.sources
                ),
                selectinload(BusinessRecord.sources),
            )
            .order_by(BusinessRecord.created_at, BusinessRecord.id)
            .limit(limit)
            .offset(offset)
        )
        records = self.session.scalars(statement).all()
        return list(records)

    def count_members(self, group_id: UUID) -> int:
        if (
            self.session.scalar(
                select(LeadGroupRecord.id).where(LeadGroupRecord.id == group_id)
            )
            is None
        ):
            raise RecordNotFoundError("Lead group not found.")
        return self.session.scalar(
            select(func.count())
            .select_from(LeadGroupMembershipRecord)
            .where(LeadGroupMembershipRecord.group_id == group_id)
        )

    def export(
        self,
        group_id: UUID,
        output_path: str,
        *,
        file_format: str,
    ) -> int:
        if file_format not in ("csv", "xlsx"):
            raise PersistenceValidationError("Unsupported export format.")
        if (
            self.session.scalar(
                select(LeadGroupRecord.id).where(LeadGroupRecord.id == group_id)
            )
            is None
        ):
            raise RecordNotFoundError("Lead group not found.")
        statement = (
            select(BusinessRecord)
            .join(
                LeadGroupMembershipRecord,
                LeadGroupMembershipRecord.business_id == BusinessRecord.id,
            )
            .where(LeadGroupMembershipRecord.group_id == group_id)
            .options(
                selectinload(BusinessRecord.contacts).selectinload(
                    BusinessContactRecord.sources
                ),
                selectinload(BusinessRecord.sources),
            )
            .order_by(BusinessRecord.created_at, BusinessRecord.id)
            .limit(MAX_GROUP_SIZE + 1)
        )
        records = self.session.scalars(statement).all()
        if len(records) > MAX_GROUP_SIZE:
            raise PersistenceValidationError("Lead group exceeds maximum export size.")
        businesses = [complete_record_to_business(record) for record in records]
        exporter = (
            export_businesses_to_csv
            if file_format == "csv"
            else export_businesses_to_excel
        )
        exporter(businesses, output_path)
        return len(businesses)
