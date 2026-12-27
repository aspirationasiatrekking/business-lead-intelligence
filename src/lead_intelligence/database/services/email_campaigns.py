"""Persistence operations for user-owned email campaign drafts."""

import re
import secrets
import unicodedata
from string import Formatter
from uuid import UUID

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from src.lead_intelligence.database.models.business import (
    BusinessContactRecord,
    BusinessRecord,
)
from src.lead_intelligence.database.models.email_campaign import (
    EmailCampaignRecipientRecord,
    EmailCampaignRecord,
    EmailSuppressionRecord,
    EmailTemplateRecord,
)
from src.lead_intelligence.email_campaigns.imports import CampaignRecipientInput

_ALLOWED_TEMPLATE_FIELDS = frozenset(
    {"business_name", "country", "city", "website", "contact_person"}
)
_TEMPLATE_FIELD = re.compile(r"^[a-z_]+$")
_FORMATTER = Formatter()
_EMAIL_LOCK_SQL = text(
    "SELECT pg_advisory_xact_lock(hashtextextended(:normalized_email, 0))"
)


def _lock_email_identities(session: Session, normalized_emails: list[str]) -> None:
    for email in sorted(set(normalized_emails)):
        session.execute(_EMAIL_LOCK_SQL, {"normalized_email": email})


class CampaignNotFoundError(LookupError):
    """The campaign or template is not available to the current user."""


class CampaignConflictError(ValueError):
    """The campaign cannot perform the requested state transition."""


def validate_template(template: str) -> None:
    if not template.strip():
        raise ValueError("Template text is required")
    try:
        for _, field_name, format_spec, conversion in _FORMATTER.parse(template):
            if field_name is None:
                continue
            if (
                not _TEMPLATE_FIELD.fullmatch(field_name)
                or field_name not in _ALLOWED_TEMPLATE_FIELDS
                or format_spec
                or conversion
            ):
                raise ValueError("Template contains an unsupported placeholder")
    except ValueError as exc:
        if str(exc) == "Template contains an unsupported placeholder":
            raise
        raise ValueError("Template contains invalid placeholder syntax") from exc


def render_plain_text(template: str, values: dict[str, str | None]) -> str:
    validate_template(template)
    safe_values = {
        field: (values.get(field) or "") for field in _ALLOWED_TEMPLATE_FIELDS
    }
    return template.format_map(safe_values)


def render_subject(template: str, values: dict[str, str | None]) -> str:
    rendered = render_plain_text(template, values)
    safe_subject = " ".join(
        "".join(
            " " if unicodedata.category(character) == "Cc" else character
            for character in rendered
        ).split()
    )
    if not safe_subject or len(safe_subject) > 998:
        raise ValueError("Personalized subject must be between 1 and 998 characters")
    return safe_subject


class EmailCampaignService:
    """Enforce campaign ownership and safe draft-only recipient changes."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def list_campaigns(
        self, owner_id: UUID, *, limit: int, offset: int
    ) -> list[tuple[EmailCampaignRecord, int]]:
        return list(
            self.session.execute(
                select(EmailCampaignRecord, func.count(EmailCampaignRecipientRecord.id))
                .outerjoin(
                    EmailCampaignRecipientRecord,
                    EmailCampaignRecipientRecord.campaign_id == EmailCampaignRecord.id,
                )
                .where(EmailCampaignRecord.created_by == owner_id)
                .group_by(EmailCampaignRecord.id)
                .order_by(EmailCampaignRecord.updated_at.desc(), EmailCampaignRecord.id)
                .limit(limit)
                .offset(offset)
            ).all()
        )

    def get_campaign(self, campaign_id: UUID, owner_id: UUID) -> EmailCampaignRecord:
        campaign = self.session.scalar(
            select(EmailCampaignRecord).where(
                EmailCampaignRecord.id == campaign_id,
                EmailCampaignRecord.created_by == owner_id,
            )
        )
        if campaign is None:
            raise CampaignNotFoundError("Campaign was not found")
        return campaign

    def create_campaign(self, owner_id: UUID, name: str) -> EmailCampaignRecord:
        normalized_name = name.strip()
        if not normalized_name or len(normalized_name) > 120:
            raise ValueError("Campaign name must be between 1 and 120 characters")
        campaign = EmailCampaignRecord(created_by=owner_id, name=normalized_name)
        self.session.add(campaign)
        self.session.flush()
        return campaign

    def update_content(
        self,
        campaign_id: UUID,
        owner_id: UUID,
        *,
        subject: str,
        body_text: str,
    ) -> EmailCampaignRecord:
        campaign = self.get_campaign(campaign_id, owner_id)
        if campaign.status not in {"draft", "ready"}:
            raise CampaignConflictError("Only a draft campaign can be edited")
        clean_subject = subject.strip()
        if (
            not clean_subject
            or len(clean_subject) > 998
            or any(character in clean_subject for character in "\r\n")
        ):
            raise ValueError("Subject must be 1-998 characters without line breaks")
        if not body_text.strip() or len(body_text) > 100_000:
            raise ValueError("Message body must be between 1 and 100,000 characters")
        validate_template(clean_subject)
        validate_template(body_text)
        campaign.subject_template = clean_subject
        campaign.body_text_template = body_text
        campaign.body_html_template = None
        campaign.status = "ready" if campaign.lawful_basis_confirmed else "draft"
        self.session.flush()
        return campaign

    def confirm_lawful_basis(
        self, campaign_id: UUID, owner_id: UUID, confirmed: bool
    ) -> EmailCampaignRecord:
        campaign = self.get_campaign(campaign_id, owner_id)
        if campaign.status not in {"draft", "ready"}:
            raise CampaignConflictError("Only a draft campaign can be changed")
        campaign.lawful_basis_confirmed = confirmed
        campaign.status = (
            "ready"
            if confirmed and campaign.subject_template and campaign.body_text_template
            else "draft"
        )
        self.session.flush()
        return campaign

    def import_recipients(
        self,
        campaign_id: UUID,
        owner_id: UUID,
        recipients: tuple[CampaignRecipientInput, ...],
    ) -> tuple[int, int, int]:
        campaign = self.get_campaign(campaign_id, owner_id)
        if campaign.status not in {"draft", "ready"}:
            raise CampaignConflictError("Recipients can only be imported to a draft")
        if len(recipients) > 1000:
            raise ValueError("A campaign import cannot exceed 1,000 recipients")
        if not recipients:
            return 0, 0, 0

        normalized_emails = sorted({item.normalized_email for item in recipients})
        _lock_email_identities(self.session, normalized_emails)
        suppressed = set(
            self.session.scalars(
                select(EmailSuppressionRecord.normalized_email).where(
                    EmailSuppressionRecord.normalized_email.in_(normalized_emails)
                )
            ).all()
        )
        values = [
            {
                "campaign_id": campaign_id,
                "source_type": "bli" if item.source_business_id else "upload",
                "source_business_id": item.source_business_id,
                "business_name": item.business_name,
                "email": item.email,
                "normalized_email": item.normalized_email,
                "country": item.country,
                "city": item.city,
                "website": item.website,
                "contact_person": item.contact_person,
                "status": (
                    "suppressed" if item.normalized_email in suppressed else "pending"
                ),
                "idempotency_key": secrets.token_hex(32),
            }
            for item in recipients
        ]
        inserted_emails = set(
            self.session.scalars(
                pg_insert(EmailCampaignRecipientRecord)
                .values(values)
                .on_conflict_do_nothing(
                    constraint="uq_email_campaign_recipient_identity"
                )
                .returning(EmailCampaignRecipientRecord.normalized_email)
            ).all()
        )
        suppressed_count = len(inserted_emails & suppressed)
        added = len(inserted_emails)
        skipped = len(recipients) - added
        self.session.flush()
        return added, suppressed_count, skipped

    def import_business_contacts(
        self,
        campaign_id: UUID,
        owner_id: UUID,
        business_ids: list[UUID],
    ) -> tuple[int, int, int, int, int]:
        if not business_ids or len(business_ids) > 100:
            raise ValueError("Select between 1 and 100 stored businesses")
        campaign = self.get_campaign(campaign_id, owner_id)
        if campaign.status not in {"draft", "ready"}:
            raise CampaignConflictError(
                "Recipients can only be added to a draft campaign"
            )
        rows = self.session.execute(
            select(BusinessRecord, BusinessContactRecord)
            .join(
                BusinessContactRecord,
                BusinessContactRecord.business_id == BusinessRecord.id,
            )
            .where(
                BusinessRecord.id.in_(set(business_ids)),
                BusinessContactRecord.contact_type == "email",
            )
            .order_by(BusinessRecord.id, BusinessContactRecord.normalized_value)
            .limit(1001)
        ).all()
        if len(rows) > 1000:
            raise ValueError(
                "Selected businesses contain more than 1,000 email contacts"
            )

        recipients: list[CampaignRecipientInput] = []
        invalid_count = 0
        seen: set[str] = set()
        businesses_with_email = {business.id for business, _ in rows}
        for business, contact in rows:
            try:
                normalized_email = validate_email(
                    contact.value, check_deliverability=False
                ).normalized.lower()
            except EmailNotValidError:
                invalid_count += 1
                continue
            if (
                not business.name.strip()
                or len(business.name) > 300
                or (business.country is not None and len(business.country) > 128)
                or (business.city is not None and len(business.city) > 256)
                or (business.website is not None and len(business.website) > 2048)
            ):
                invalid_count += 1
                continue
            if normalized_email in seen:
                continue
            seen.add(normalized_email)
            recipients.append(
                CampaignRecipientInput(
                    business_name=business.name,
                    email=contact.value,
                    normalized_email=normalized_email,
                    source_business_id=business.id,
                    country=business.country,
                    city=business.city,
                    website=business.website,
                )
            )
        added, suppressed, skipped = self.import_recipients(
            campaign_id, owner_id, tuple(recipients)
        )
        no_email_count = len(set(business_ids) - businesses_with_email)
        return added, suppressed, skipped, invalid_count, no_email_count

    def create_template(
        self,
        owner_id: UUID,
        *,
        name: str,
        subject: str,
        body_text: str,
    ) -> EmailTemplateRecord:
        clean_name = name.strip()
        if not clean_name or len(clean_name) > 100:
            raise ValueError("Template name must be between 1 and 100 characters")
        subject = subject.strip()
        if not subject or len(subject) > 998 or any(c in subject for c in "\r\n"):
            raise ValueError("Subject must be 1-998 characters without line breaks")
        if not body_text.strip() or len(body_text) > 100_000:
            raise ValueError("Message body must be between 1 and 100,000 characters")
        validate_template(subject)
        validate_template(body_text)
        normalized_name = " ".join(clean_name.casefold().split())
        existing = self.session.scalar(
            select(EmailTemplateRecord.id).where(
                EmailTemplateRecord.created_by == owner_id,
                EmailTemplateRecord.normalized_name == normalized_name,
            )
        )
        if existing is not None:
            raise CampaignConflictError("Template name already exists")
        template = EmailTemplateRecord(
            created_by=owner_id,
            name=clean_name,
            normalized_name=normalized_name,
            subject_template=subject,
            body_text_template=body_text,
        )
        self.session.add(template)
        self.session.flush()
        return template

    def list_templates(self, owner_id: UUID) -> list[EmailTemplateRecord]:
        return list(
            self.session.scalars(
                select(EmailTemplateRecord)
                .where(EmailTemplateRecord.created_by == owner_id)
                .order_by(EmailTemplateRecord.normalized_name, EmailTemplateRecord.id)
            ).all()
        )

    def apply_template(
        self, campaign_id: UUID, owner_id: UUID, template_id: UUID
    ) -> EmailCampaignRecord:
        campaign = self.get_campaign(campaign_id, owner_id)
        if campaign.status not in {"draft", "ready"}:
            raise CampaignConflictError("Only a draft campaign can be edited")
        template = self.session.scalar(
            select(EmailTemplateRecord).where(
                EmailTemplateRecord.id == template_id,
                EmailTemplateRecord.created_by == owner_id,
            )
        )
        if template is None:
            raise CampaignNotFoundError("Template was not found")
        campaign.subject_template = template.subject_template
        campaign.body_text_template = template.body_text_template
        campaign.body_html_template = None
        campaign.status = "ready" if campaign.lawful_basis_confirmed else "draft"
        self.session.flush()
        return campaign

    def add_suppression(
        self,
        normalized_email: str,
        reason: str,
        source_recipient_id: UUID | None = None,
    ) -> bool:
        try:
            email = validate_email(
                normalized_email.strip(), check_deliverability=False
            ).normalized.lower()
        except EmailNotValidError as exc:
            raise ValueError("Invalid email address") from exc
        if reason not in {"unsubscribe", "bounce", "complaint", "manual"}:
            raise ValueError("Invalid suppression reason")
        _lock_email_identities(self.session, [email])
        inserted = self.session.scalar(
            pg_insert(EmailSuppressionRecord)
            .values(
                normalized_email=email,
                reason=reason,
                source_recipient_id=source_recipient_id,
            )
            .on_conflict_do_nothing(constraint="uq_email_suppressions_email")
            .returning(EmailSuppressionRecord.id)
        )
        if inserted is None:
            return False
        self.session.execute(
            update(EmailCampaignRecipientRecord)
            .where(
                EmailCampaignRecipientRecord.normalized_email == email,
                EmailCampaignRecipientRecord.status.in_(("pending", "queued")),
            )
            .values(status="suppressed", next_attempt_at=None, claimed_at=None)
        )
        self.session.flush()
        return True
