"""Persistence operations for user-owned email campaign drafts and delivery."""

import re
import secrets
import unicodedata
from datetime import UTC, datetime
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
    EmailCampaignEventRecord,
    EmailCampaignRecipientRecord,
    EmailCampaignRecord,
    EmailSuppressionRecord,
    EmailTemplateRecord,
)
from src.lead_intelligence.email_campaigns.imports import (
    CampaignRecipientInput,
    derive_business_name,
    split_email_values,
)

TEMPLATE_PLACEHOLDERS = (
    "business_name",
    "contact_person",
    "city",
    "country",
    "location",
    "website",
    "email",
    "address",
    "category",
    "phone",
)
_ALLOWED_TEMPLATE_FIELDS = frozenset(TEMPLATE_PLACEHOLDERS)
_TEMPLATE_FIELD = re.compile(r"^[a-z_]+$")
_FORMATTER = Formatter()
_EMAIL_LOCK_SQL = text(
    "SELECT pg_advisory_xact_lock(hashtextextended(:normalized_email, 0))"
)
_EDITABLE_STATUSES = frozenset({"draft", "ready", "paused", "failed"})


def _lock_email_identities(session: Session, normalized_emails: list[str]) -> None:
    for email in sorted(set(normalized_emails)):
        session.execute(_EMAIL_LOCK_SQL, {"normalized_email": email})


def _clean_single_line(value: str | None, *, field: str, limit: int) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > limit or any(ch in cleaned for ch in "\r\n"):
        raise ValueError(
            f"{field} must be up to {limit} characters without line breaks"
        )
    return cleaned


def _validate_optional_email(value: str | None, *, field: str) -> str | None:
    cleaned = _clean_single_line(value, field=field, limit=320)
    if cleaned is None:
        return None
    try:
        return validate_email(cleaned, check_deliverability=False).normalized
    except EmailNotValidError as exc:
        raise ValueError(f"Invalid {field.lower()}") from exc


def recipient_template_values(
    recipient: EmailCampaignRecipientRecord,
) -> dict[str, str | None]:
    location_parts = [
        part.strip()
        for part in (recipient.city, recipient.country)
        if part and part.strip()
    ]
    return {
        "business_name": recipient.business_name,
        "country": recipient.country,
        "city": recipient.city,
        "location": ", ".join(location_parts) if location_parts else None,
        "website": recipient.website,
        "contact_person": recipient.contact_person,
        "email": recipient.email,
        "address": recipient.address,
        "category": recipient.category,
        "phone": recipient.phone,
    }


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
    if not safe_values["location"]:
        parts = [
            part.strip()
            for part in (values.get("city"), values.get("country"))
            if part and part.strip()
        ]
        safe_values["location"] = ", ".join(parts)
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
    """Enforce campaign ownership and safe recipient/template/send changes."""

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

    def create_campaign(
        self,
        owner_id: UUID,
        name: str,
        *,
        sender_name: str | None = None,
        sender_email: str | None = None,
        reply_to_email: str | None = None,
    ) -> EmailCampaignRecord:
        normalized_name = name.strip()
        if not normalized_name or len(normalized_name) > 120:
            raise ValueError("Campaign name must be between 1 and 120 characters")
        campaign = EmailCampaignRecord(
            created_by=owner_id,
            name=normalized_name,
            sender_name=_clean_single_line(sender_name, field="Sender name", limit=120),
            sender_email=_validate_optional_email(sender_email, field="Sender email"),
            reply_to_email=_validate_optional_email(
                reply_to_email, field="Reply-to email"
            ),
        )
        self.session.add(campaign)
        self.session.flush()
        return campaign

    def delete_campaign(self, campaign_id: UUID, owner_id: UUID) -> None:
        campaign = self.get_campaign(campaign_id, owner_id)
        if campaign.status == "sending":
            raise CampaignConflictError("Cannot delete a campaign while sending")
        self.session.delete(campaign)
        self.session.flush()

    def update_sender(
        self,
        campaign_id: UUID,
        owner_id: UUID,
        *,
        sender_name: str | None,
        sender_email: str | None,
        reply_to_email: str | None,
    ) -> EmailCampaignRecord:
        campaign = self.get_campaign(campaign_id, owner_id)
        if campaign.status == "sending":
            raise CampaignConflictError("Cannot edit sender while campaign is sending")
        campaign.sender_name = _clean_single_line(
            sender_name, field="Sender name", limit=120
        )
        campaign.sender_email = _validate_optional_email(
            sender_email, field="Sender email"
        )
        campaign.reply_to_email = _validate_optional_email(
            reply_to_email, field="Reply-to email"
        )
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
        if campaign.status not in _EDITABLE_STATUSES:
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
        if campaign.status not in _EDITABLE_STATUSES:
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
        if campaign.status not in _EDITABLE_STATUSES:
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
                "address": item.address,
                "category": item.category,
                "phone": item.phone,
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

    def add_manual_recipients(
        self,
        campaign_id: UUID,
        owner_id: UUID,
        *,
        email: str,
        business_name: str | None = None,
        country: str | None = None,
        city: str | None = None,
        website: str | None = None,
        contact_person: str | None = None,
        address: str | None = None,
        category: str | None = None,
        phone: str | None = None,
    ) -> tuple[int, int, int, list[str]]:
        candidates = split_email_values(email)
        if not candidates:
            raise ValueError("Enter at least one email address")
        if len(candidates) > 100:
            raise ValueError("Add up to 100 email addresses at a time")

        clean_business_name = _clean_single_line(
            business_name, field="Business name", limit=300
        )
        clean_country = _clean_single_line(country, field="Country", limit=128)
        clean_city = _clean_single_line(city, field="City", limit=256)
        clean_website = _clean_single_line(website, field="Website", limit=2048)
        clean_contact = _clean_single_line(
            contact_person, field="Contact person", limit=200
        )
        clean_address = _clean_single_line(address, field="Address", limit=1000)
        clean_category = _clean_single_line(category, field="Category", limit=256)
        clean_phone = _clean_single_line(phone, field="Phone", limit=128)

        parsed: list[CampaignRecipientInput] = []
        invalid: list[str] = []
        seen: set[str] = set()
        for candidate in candidates:
            try:
                normalized_email = validate_email(
                    candidate, check_deliverability=False
                ).normalized.lower()
            except EmailNotValidError:
                invalid.append(candidate)
                continue
            if normalized_email in seen:
                continue
            seen.add(normalized_email)
            parsed.append(
                CampaignRecipientInput(
                    business_name=clean_business_name
                    or derive_business_name(normalized_email),
                    email=candidate,
                    normalized_email=normalized_email,
                    country=clean_country,
                    city=clean_city,
                    website=clean_website,
                    contact_person=clean_contact,
                    address=clean_address,
                    category=clean_category,
                    phone=clean_phone,
                )
            )
        if not parsed:
            raise ValueError("No valid email addresses found")
        added, suppressed, skipped = self.import_recipients(
            campaign_id, owner_id, tuple(parsed)
        )
        return added, suppressed, skipped, invalid

    def delete_recipient(
        self, campaign_id: UUID, owner_id: UUID, recipient_id: UUID
    ) -> None:
        campaign = self.get_campaign(campaign_id, owner_id)
        if campaign.status == "sending":
            raise CampaignConflictError(
                "Recipients cannot be removed while campaign is sending"
            )
        recipient = self.session.scalar(
            select(EmailCampaignRecipientRecord).where(
                EmailCampaignRecipientRecord.id == recipient_id,
                EmailCampaignRecipientRecord.campaign_id == campaign.id,
            )
        )
        if recipient is None:
            raise CampaignNotFoundError("Recipient was not found")
        self.session.delete(recipient)
        self.session.flush()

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
        if campaign.status not in _EDITABLE_STATUSES:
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

    def recipient_counts_by_status(self, campaign_id: UUID) -> dict[str, int]:
        rows = self.session.execute(
            select(
                EmailCampaignRecipientRecord.status,
                func.count(EmailCampaignRecipientRecord.id),
            )
            .where(EmailCampaignRecipientRecord.campaign_id == campaign_id)
            .group_by(EmailCampaignRecipientRecord.status)
        ).all()
        return {str(status): int(count) for status, count in rows}

    def retry_failed_recipients(self, campaign_id: UUID, owner_id: UUID) -> int:
        """Reset failed recipients back to pending so the user can re-send them."""
        campaign = self.get_campaign(campaign_id, owner_id)
        if campaign.status == "sending":
            raise CampaignConflictError(
                "Cannot retry failed recipients while campaign is sending"
            )
        result = self.session.execute(
            update(EmailCampaignRecipientRecord)
            .where(
                EmailCampaignRecipientRecord.campaign_id == campaign.id,
                EmailCampaignRecipientRecord.status == "failed",
            )
            .values(
                status="pending",
                last_error_code=None,
                claimed_at=None,
                next_attempt_at=None,
            )
        )
        reset_count = int(result.rowcount or 0)
        if reset_count > 0:
            campaign.status = (
                "ready"
                if campaign.lawful_basis_confirmed
                and campaign.subject_template
                and campaign.body_text_template
                else "draft"
            )
        self.session.flush()
        return reset_count

    def record_send_results(
        self,
        campaign_id: UUID,
        owner_id: UUID,
        outcomes: list[tuple[UUID, bool, str | None, str | None]],
        *,
        provider_name: str = "smtp",
    ) -> tuple[int, int, str]:
        """Persist per-recipient outcomes and compute updated campaign status."""
        campaign = self.get_campaign(campaign_id, owner_id)
        now = datetime.now(UTC)
        sent_count = 0
        failed_count = 0
        for recipient_id, ok, message_id, error_code in outcomes:
            recipient = self.session.scalar(
                select(EmailCampaignRecipientRecord).where(
                    EmailCampaignRecipientRecord.id == recipient_id,
                    EmailCampaignRecipientRecord.campaign_id == campaign.id,
                )
            )
            if recipient is None:
                continue
            recipient.attempts = min(recipient.attempts + 1, 10)
            recipient.claimed_at = None
            if ok:
                recipient.status = "sent"
                recipient.sent_at = now
                recipient.provider_message_id = message_id[:256] if message_id else None
                recipient.last_error_code = None
                sent_count += 1
                event_type = "sent"
            else:
                recipient.status = "failed"
                recipient.last_error_code = (error_code or "smtp_send_failed")[:64]
                failed_count += 1
                event_type = "failed"
            self.session.add(
                EmailCampaignEventRecord(
                    recipient_id=recipient.id,
                    provider_name=provider_name,
                    provider_event_id=f"{recipient.id}:{recipient.attempts}:{event_type}",
                    event_type=event_type,
                    provider_message_id=recipient.provider_message_id,
                    occurred_at=now,
                )
            )
        remaining_pending = (
            self.session.scalar(
                select(func.count(EmailCampaignRecipientRecord.id)).where(
                    EmailCampaignRecipientRecord.campaign_id == campaign.id,
                    EmailCampaignRecipientRecord.status == "pending",
                )
            )
            or 0
        )
        if failed_count == 0 and remaining_pending == 0:
            campaign.status = "completed"
            campaign.completed_at = now
        elif sent_count == 0 and failed_count > 0:
            campaign.status = "failed"
        else:
            campaign.status = "paused"
        self.session.flush()
        return sent_count, failed_count, campaign.status
