"""Authenticated endpoints for email campaign drafting, imports, and SMTP delivery."""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.lead_intelligence.api.auth import require_user
from src.lead_intelligence.api.dependencies import get_session
from src.lead_intelligence.auth.service import Principal
from src.lead_intelligence.database.models.email_campaign import (
    EmailCampaignRecipientRecord,
    EmailCampaignRecord,
)
from src.lead_intelligence.database.services.email_campaigns import (
    TEMPLATE_PLACEHOLDERS,
    CampaignConflictError,
    CampaignNotFoundError,
    EmailCampaignService,
    recipient_template_values,
    render_plain_text,
    render_subject,
)
from src.lead_intelligence.email_campaigns.imports import (
    MAX_IMPORT_BYTES,
    ImportFormatError,
    preview_recipient_file,
)
from src.lead_intelligence.email_campaigns.sender import (
    EmailSenderProtocol,
    OutboundEmail,
    SmtpConfig,
    create_email_sender,
)

router = APIRouter(prefix="/api/v1/email-campaigns", tags=["Email campaigns"])
templates_router = APIRouter(prefix="/api/v1/email-templates", tags=["Email campaigns"])

SessionDep = Annotated[Session, Depends(get_session)]
UserDep = Annotated[Principal, Depends(require_user)]


def get_smtp_config() -> SmtpConfig:
    return SmtpConfig.load()


def get_email_sender(config: SmtpConfig) -> EmailSenderProtocol:
    return create_email_sender(config)


class CampaignCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=120)
    sender_name: str | None = Field(default=None, max_length=120)
    sender_email: str | None = Field(default=None, max_length=320)
    reply_to_email: str | None = Field(default=None, max_length=320)


class CampaignSenderUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    sender_name: str | None = Field(default=None, max_length=120)
    sender_email: str | None = Field(default=None, max_length=320)
    reply_to_email: str | None = Field(default=None, max_length=320)


class CampaignContent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subject: str = Field(min_length=1, max_length=998)
    body_text: str = Field(min_length=1, max_length=100_000)


class LawfulBasisConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    confirmed: bool


class TemplateCreate(CampaignContent):
    name: str = Field(min_length=1, max_length=100)


class TemplateApply(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    template_id: UUID


class SuppressionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    email: str = Field(min_length=3, max_length=320)


class BusinessImportInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    business_ids: list[UUID] = Field(min_length=1, max_length=100)


class ManualRecipientInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    email: str = Field(min_length=3, max_length=10_000)
    business_name: str | None = Field(default=None, max_length=300)
    country: str | None = Field(default=None, max_length=128)
    city: str | None = Field(default=None, max_length=256)
    website: str | None = Field(default=None, max_length=2048)
    contact_person: str | None = Field(default=None, max_length=200)
    address: str | None = Field(default=None, max_length=1000)
    category: str | None = Field(default=None, max_length=256)
    phone: str | None = Field(default=None, max_length=128)


class TestSendInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    recipient_email: str = Field(min_length=3, max_length=320)


class CampaignConfigResponse(BaseModel):
    sending_enabled: bool
    provider: Literal["brevo", "smtp"] | None = None
    default_sender_email: str | None
    default_sender_name: str | None
    allowed_senders: list[str]
    max_batch_size: int
    placeholders: list[str]


class CampaignSummary(BaseModel):
    id: UUID
    name: str
    status: str
    recipient_count: int
    lawful_basis_confirmed: bool
    sender_name: str | None = None
    sender_email: str | None = None
    reply_to_email: str | None = None
    created_at: datetime
    updated_at: datetime


class CampaignDetail(CampaignSummary):
    subject_template: str | None
    body_text_template: str | None
    status_counts: dict[str, int] = Field(default_factory=dict)


class CampaignList(BaseModel):
    items: list[CampaignSummary]
    limit: int
    offset: int
    has_more: bool


class ImportRowIssue(BaseModel):
    row: int
    message: str


class ImportPreviewRecipient(BaseModel):
    business_name: str
    email: str
    country: str | None = None
    city: str | None = None
    contact_person: str | None = None


class ImportPreviewResponse(BaseModel):
    total_rows: int
    valid_rows: int
    errors: list[ImportRowIssue]
    sample_recipients: list[ImportPreviewRecipient] = Field(default_factory=list)


class ImportResult(BaseModel):
    added: int
    suppressed: int
    skipped_duplicates: int
    invalid_rows: list[ImportRowIssue]


class ManualRecipientResult(BaseModel):
    added: int
    suppressed: int
    skipped_duplicates: int
    invalid_emails: list[str]


class BusinessImportResult(BaseModel):
    added: int
    suppressed: int
    skipped_duplicates: int
    invalid_contacts: int
    businesses_without_email: int


class RecipientResponse(BaseModel):
    id: UUID
    business_name: str
    email: str
    country: str | None
    city: str | None
    website: str | None = None
    contact_person: str | None = None
    address: str | None = None
    category: str | None = None
    phone: str | None = None
    status: str
    last_error_code: str | None
    rendered_subject: str | None = None
    rendered_body_text: str | None = None


class RecipientPage(BaseModel):
    items: list[RecipientResponse]
    limit: int
    offset: int
    has_more: bool


class TemplateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    subject_template: str
    body_text_template: str
    created_at: datetime
    updated_at: datetime


class TemplateList(BaseModel):
    items: list[TemplateResponse]


class LaunchResult(BaseModel):
    status: str
    attempted: int
    sent: int
    failed: int
    skipped_suppressed: int
    remaining_pending: int


class TestSendResult(BaseModel):
    sent: bool
    recipient_email: str
    message_id: str | None = None


class RetryFailedResult(BaseModel):
    reset_count: int


def _summary(campaign: EmailCampaignRecord, recipient_count: int) -> CampaignSummary:
    return CampaignSummary(
        id=campaign.id,
        name=campaign.name,
        status=campaign.status,
        recipient_count=recipient_count,
        lawful_basis_confirmed=campaign.lawful_basis_confirmed,
        sender_name=campaign.sender_name,
        sender_email=campaign.sender_email,
        reply_to_email=campaign.reply_to_email,
        created_at=campaign.created_at,
        updated_at=campaign.updated_at,
    )


def _recipient_count(session: Session, campaign_id: UUID) -> int:
    return (
        session.scalar(
            select(func.count(EmailCampaignRecipientRecord.id)).where(
                EmailCampaignRecipientRecord.campaign_id == campaign_id
            )
        )
        or 0
    )


def _detail(session: Session, campaign: EmailCampaignRecord) -> CampaignDetail:
    service = EmailCampaignService(session)
    counts = service.recipient_counts_by_status(campaign.id)
    total = sum(counts.values())
    return CampaignDetail(
        **_summary(campaign, total).model_dump(),
        subject_template=campaign.subject_template,
        body_text_template=campaign.body_text_template,
        status_counts=counts,
    )


def _run[Result](service_call: Callable[[], Result]) -> Result:
    try:
        return service_call()
    except CampaignNotFoundError as exc:
        raise HTTPException(
            status_code=404, detail="Campaign or template not found"
        ) from exc
    except CampaignConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/config")
def get_campaign_config(
    principal: UserDep,
    smtp_config: Annotated[SmtpConfig, Depends(get_smtp_config)],
) -> CampaignConfigResponse:
    del principal
    return CampaignConfigResponse(
        sending_enabled=smtp_config.is_ready,
        provider=smtp_config.active_provider,
        default_sender_email=smtp_config.default_sender_email,
        default_sender_name=smtp_config.default_sender_name,
        allowed_senders=sorted(smtp_config.allowed_senders),
        max_batch_size=smtp_config.max_batch_size,
        placeholders=list(TEMPLATE_PLACEHOLDERS),
    )


@router.get("")
def list_campaigns(
    session: SessionDep,
    principal: UserDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=2_147_483_647)] = 0,
) -> CampaignList:
    rows = EmailCampaignService(session).list_campaigns(
        principal.id, limit=limit + 1, offset=offset
    )
    return CampaignList(
        items=[_summary(campaign, count) for campaign, count in rows[:limit]],
        limit=limit,
        offset=offset,
        has_more=len(rows) > limit,
    )


@router.post("", status_code=201)
def create_campaign(
    body: CampaignCreate,
    request: Request,
    principal: UserDep,
    smtp_config: Annotated[SmtpConfig, Depends(get_smtp_config)],
) -> CampaignDetail:
    sender_email = body.sender_email or smtp_config.default_sender_email
    sender_name = body.sender_name or smtp_config.default_sender_name
    with request.app.state.session_factory.begin() as session:
        campaign = _run(
            lambda: EmailCampaignService(session).create_campaign(
                principal.id,
                body.name,
                sender_name=sender_name,
                sender_email=sender_email,
                reply_to_email=body.reply_to_email,
            )
        )
        return _detail(session, campaign)


@router.get("/{campaign_id}")
def get_campaign(
    campaign_id: UUID, session: SessionDep, principal: UserDep
) -> CampaignDetail:
    service = EmailCampaignService(session)
    campaign = _run(lambda: service.get_campaign(campaign_id, principal.id))
    return _detail(session, campaign)


@router.delete("/{campaign_id}", status_code=204)
def delete_campaign(
    campaign_id: UUID, request: Request, principal: UserDep
) -> Response:
    with request.app.state.session_factory.begin() as session:
        _run(
            lambda: EmailCampaignService(session).delete_campaign(
                campaign_id, principal.id
            )
        )
    return Response(status_code=204)


@router.patch("/{campaign_id}/sender")
def update_campaign_sender(
    campaign_id: UUID,
    body: CampaignSenderUpdate,
    request: Request,
    principal: UserDep,
) -> CampaignDetail:
    with request.app.state.session_factory.begin() as session:
        campaign = _run(
            lambda: EmailCampaignService(session).update_sender(
                campaign_id,
                principal.id,
                sender_name=body.sender_name,
                sender_email=body.sender_email,
                reply_to_email=body.reply_to_email,
            )
        )
        return _detail(session, campaign)


@router.patch("/{campaign_id}/content")
def update_campaign_content(
    campaign_id: UUID,
    body: CampaignContent,
    request: Request,
    principal: UserDep,
) -> CampaignDetail:
    with request.app.state.session_factory.begin() as session:
        campaign = _run(
            lambda: EmailCampaignService(session).update_content(
                campaign_id,
                principal.id,
                subject=body.subject,
                body_text=body.body_text,
            )
        )
        return _detail(session, campaign)


@router.patch("/{campaign_id}/lawful-basis")
def confirm_lawful_basis(
    campaign_id: UUID,
    body: LawfulBasisConfirmation,
    request: Request,
    principal: UserDep,
) -> CampaignDetail:
    with request.app.state.session_factory.begin() as session:
        campaign = _run(
            lambda: EmailCampaignService(session).confirm_lawful_basis(
                campaign_id, principal.id, body.confirmed
            )
        )
        return _detail(session, campaign)


@router.post("/{campaign_id}/import/preview")
async def preview_import(
    campaign_id: UUID,
    request: Request,
    principal: UserDep,
    file_format: Annotated[Literal["csv", "xlsx"], Query(alias="format")],
    session: SessionDep,
) -> ImportPreviewResponse:
    _run(lambda: EmailCampaignService(session).get_campaign(campaign_id, principal.id))
    content_type = (
        request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    )
    expected_type = (
        "text/csv"
        if file_format == "csv"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    if content_type != expected_type:
        raise HTTPException(status_code=415, detail="Unsupported import content type")
    data = await request.body()
    if len(data) > MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="Import exceeds the 5 MiB limit")
    try:
        preview = preview_recipient_file(data, file_format)
    except ImportFormatError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return ImportPreviewResponse(
        total_rows=preview.total_rows,
        valid_rows=len(preview.recipients),
        errors=[
            ImportRowIssue(row=error.row, message=error.message)
            for error in preview.errors
        ],
        sample_recipients=[
            ImportPreviewRecipient(
                business_name=item.business_name,
                email=item.email,
                country=item.country,
                city=item.city,
                contact_person=item.contact_person,
            )
            for item in preview.recipients[:20]
        ],
    )


@router.post("/{campaign_id}/import")
async def import_recipients(
    campaign_id: UUID,
    request: Request,
    principal: UserDep,
    file_format: Annotated[Literal["csv", "xlsx"], Query(alias="format")],
    session: SessionDep,
) -> ImportResult:
    _run(lambda: EmailCampaignService(session).get_campaign(campaign_id, principal.id))
    content_type = (
        request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    )
    expected_type = (
        "text/csv"
        if file_format == "csv"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    if content_type != expected_type:
        raise HTTPException(status_code=415, detail="Unsupported import content type")
    data = await request.body()
    if len(data) > MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="Import exceeds the 5 MiB limit")
    try:
        preview = preview_recipient_file(data, file_format)
    except ImportFormatError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    with request.app.state.session_factory.begin() as session:
        counts = _run(
            lambda: EmailCampaignService(session).import_recipients(
                campaign_id, principal.id, preview.recipients
            )
        )
    return ImportResult(
        added=counts[0],
        suppressed=counts[1],
        skipped_duplicates=counts[2],
        invalid_rows=[
            ImportRowIssue(row=error.row, message=error.message)
            for error in preview.errors
        ],
    )


@router.post("/{campaign_id}/recipients", status_code=201)
def add_manual_recipient(
    campaign_id: UUID,
    body: ManualRecipientInput,
    request: Request,
    principal: UserDep,
) -> ManualRecipientResult:
    with request.app.state.session_factory.begin() as session:
        added, suppressed, skipped, invalid = _run(
            lambda: EmailCampaignService(session).add_manual_recipients(
                campaign_id,
                principal.id,
                email=body.email,
                business_name=body.business_name,
                country=body.country,
                city=body.city,
                website=body.website,
                contact_person=body.contact_person,
                address=body.address,
                category=body.category,
                phone=body.phone,
            )
        )
    return ManualRecipientResult(
        added=added,
        suppressed=suppressed,
        skipped_duplicates=skipped,
        invalid_emails=invalid,
    )


@router.delete("/{campaign_id}/recipients/{recipient_id}", status_code=204)
def delete_recipient(
    campaign_id: UUID,
    recipient_id: UUID,
    request: Request,
    principal: UserDep,
) -> Response:
    with request.app.state.session_factory.begin() as session:
        _run(
            lambda: EmailCampaignService(session).delete_recipient(
                campaign_id, principal.id, recipient_id
            )
        )
    return Response(status_code=204)


@router.post("/{campaign_id}/import-businesses")
def import_business_contacts(
    campaign_id: UUID,
    body: BusinessImportInput,
    request: Request,
    principal: UserDep,
) -> BusinessImportResult:
    with request.app.state.session_factory.begin() as session:
        counts = _run(
            lambda: EmailCampaignService(session).import_business_contacts(
                campaign_id, principal.id, body.business_ids
            )
        )
    return BusinessImportResult(
        added=counts[0],
        suppressed=counts[1],
        skipped_duplicates=counts[2],
        invalid_contacts=counts[3],
        businesses_without_email=counts[4],
    )


@router.get("/{campaign_id}/recipients")
def list_recipients(
    campaign_id: UUID,
    session: SessionDep,
    principal: UserDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=2_147_483_647)] = 0,
) -> RecipientPage:
    service = EmailCampaignService(session)
    campaign = _run(lambda: service.get_campaign(campaign_id, principal.id))
    records = session.scalars(
        select(EmailCampaignRecipientRecord)
        .where(EmailCampaignRecipientRecord.campaign_id == campaign.id)
        .order_by(
            EmailCampaignRecipientRecord.created_at, EmailCampaignRecipientRecord.id
        )
        .limit(limit + 1)
        .offset(offset)
    ).all()
    items = []
    for recipient in records[:limit]:
        values = recipient_template_values(recipient)
        rendered_subject = (
            render_subject(campaign.subject_template, values)
            if campaign.subject_template
            else None
        )
        rendered_body = (
            render_plain_text(campaign.body_text_template, values)
            if campaign.body_text_template
            else None
        )
        items.append(
            RecipientResponse(
                id=recipient.id,
                business_name=recipient.business_name,
                email=recipient.email,
                country=recipient.country,
                city=recipient.city,
                website=recipient.website,
                contact_person=recipient.contact_person,
                address=recipient.address,
                category=recipient.category,
                phone=recipient.phone,
                status=recipient.status,
                last_error_code=recipient.last_error_code,
                rendered_subject=rendered_subject,
                rendered_body_text=rendered_body,
            )
        )
    return RecipientPage(
        items=items, limit=limit, offset=offset, has_more=len(records) > limit
    )


@templates_router.get("")
def list_templates(session: SessionDep, principal: UserDep) -> TemplateList:
    templates = EmailCampaignService(session).list_templates(principal.id)
    return TemplateList(
        items=[TemplateResponse.model_validate(row) for row in templates]
    )


@templates_router.post("", status_code=201)
def create_template(
    body: TemplateCreate, request: Request, principal: UserDep
) -> TemplateResponse:
    with request.app.state.session_factory.begin() as session:
        try:
            template = EmailCampaignService(session).create_template(
                principal.id,
                name=body.name,
                subject=body.subject,
                body_text=body.body_text,
            )
        except CampaignConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return TemplateResponse.model_validate(template)


@router.post("/{campaign_id}/template")
def apply_template(
    campaign_id: UUID,
    body: TemplateApply,
    request: Request,
    principal: UserDep,
) -> CampaignDetail:
    with request.app.state.session_factory.begin() as session:
        campaign = _run(
            lambda: EmailCampaignService(session).apply_template(
                campaign_id, principal.id, body.template_id
            )
        )
        return _detail(session, campaign)


@router.post("/{campaign_id}/test-send")
def send_test_email(
    campaign_id: UUID,
    body: TestSendInput,
    session: SessionDep,
    principal: UserDep,
    smtp_config: Annotated[SmtpConfig, Depends(get_smtp_config)],
) -> TestSendResult:
    campaign = _run(
        lambda: EmailCampaignService(session).get_campaign(campaign_id, principal.id)
    )
    if not smtp_config.is_ready:
        raise HTTPException(
            status_code=503,
            detail=(
                "Outbound email delivery is disabled until a provider and sender "
                "are approved."
            ),
        )
    sender_email = campaign.sender_email or smtp_config.default_sender_email
    sender_name = campaign.sender_name or smtp_config.default_sender_name
    if not sender_email:
        raise HTTPException(status_code=422, detail="Set a sender email before sending")
    if not smtp_config.is_sender_allowed(sender_email):
        raise HTTPException(
            status_code=422, detail="Sender email is not in the allowed sender list"
        )
    if not campaign.subject_template or not campaign.body_text_template:
        raise HTTPException(
            status_code=422, detail="Save a subject and message body before sending"
        )
    try:
        target_email = validate_email(
            body.recipient_email.strip(), check_deliverability=False
        ).normalized
    except EmailNotValidError as exc:
        raise HTTPException(
            status_code=422, detail="Invalid test recipient email"
        ) from exc

    first_recipient = session.scalar(
        select(EmailCampaignRecipientRecord)
        .where(EmailCampaignRecipientRecord.campaign_id == campaign.id)
        .order_by(
            EmailCampaignRecipientRecord.created_at, EmailCampaignRecipientRecord.id
        )
        .limit(1)
    )
    sample_values: dict[str, str | None] = (
        recipient_template_values(first_recipient)
        if first_recipient is not None
        else {
            "business_name": "Example Trekking Co.",
            "contact_person": "Alex",
            "city": "Kathmandu",
            "country": "Nepal",
            "location": "Kathmandu, Nepal",
            "website": "https://example.com",
            "email": target_email,
            "address": "Thamel, Kathmandu",
            "category": "Tour Operator",
            "phone": "+977-1-5550100",
        }
    )
    subject = f"[TEST] {render_subject(campaign.subject_template, sample_values)}"
    body_text = render_plain_text(campaign.body_text_template, sample_values)
    sender = get_email_sender(smtp_config)
    ok, message_id, error_code = sender.send_one(
        OutboundEmail(
            sender_email=sender_email,
            sender_name=sender_name,
            reply_to_email=campaign.reply_to_email,
            recipient_email=target_email,
            subject=subject,
            body_text=body_text,
        )
    )
    if not ok:
        raise HTTPException(
            status_code=502,
            detail=f"Test email failed ({error_code or 'smtp_send_failed'}).",
        )
    return TestSendResult(
        sent=True, recipient_email=target_email, message_id=message_id
    )


@router.post("/{campaign_id}/launch")
def launch_campaign(
    campaign_id: UUID,
    request: Request,
    session: SessionDep,
    principal: UserDep,
    smtp_config: Annotated[SmtpConfig, Depends(get_smtp_config)],
) -> LaunchResult:
    campaign = _run(
        lambda: EmailCampaignService(session).get_campaign(campaign_id, principal.id)
    )
    if not smtp_config.is_ready:
        raise HTTPException(
            status_code=503,
            detail=(
                "Outbound email delivery is disabled until a provider and sender "
                "are approved."
            ),
        )
    if not campaign.lawful_basis_confirmed:
        raise HTTPException(
            status_code=422,
            detail="Confirm the lawful-basis acknowledgement before sending.",
        )
    sender_email = campaign.sender_email or smtp_config.default_sender_email
    sender_name = campaign.sender_name or smtp_config.default_sender_name
    if not sender_email:
        raise HTTPException(
            status_code=422, detail="Set a sender email before sending."
        )
    if not smtp_config.is_sender_allowed(sender_email):
        raise HTTPException(
            status_code=422,
            detail="Sender email is not in the allowed sender list.",
        )
    if not campaign.subject_template or not campaign.body_text_template:
        raise HTTPException(
            status_code=422,
            detail="Save a subject and message body before sending.",
        )

    pending_recipients = list(
        session.scalars(
            select(EmailCampaignRecipientRecord)
            .where(
                EmailCampaignRecipientRecord.campaign_id == campaign.id,
                EmailCampaignRecipientRecord.status == "pending",
            )
            .order_by(
                EmailCampaignRecipientRecord.created_at, EmailCampaignRecipientRecord.id
            )
            .limit(smtp_config.max_batch_size)
        ).all()
    )
    suppressed_count = (
        session.scalar(
            select(func.count(EmailCampaignRecipientRecord.id)).where(
                EmailCampaignRecipientRecord.campaign_id == campaign.id,
                EmailCampaignRecipientRecord.status == "suppressed",
            )
        )
        or 0
    )
    if not pending_recipients:
        raise HTTPException(
            status_code=422,
            detail="No pending recipients to send to.",
        )

    # Claim campaign atomically before starting slow SMTP calls.
    now = datetime.now(UTC)
    payloads: list[OutboundEmail] = []
    recipient_ids: list[UUID] = []
    with request.app.state.session_factory.begin() as write_session:
        managed = write_session.scalar(
            select(EmailCampaignRecord)
            .where(
                EmailCampaignRecord.id == campaign_id,
                EmailCampaignRecord.created_by == principal.id,
            )
            .with_for_update()
        )
        if managed is None:
            raise HTTPException(
                status_code=404, detail="Campaign or template not found"
            )
        if managed.status == "sending":
            raise HTTPException(status_code=409, detail="Campaign is already sending.")
        managed.status = "sending"
        managed.launch_confirmed_by = principal.id
        managed.launch_confirmed_at = now
        managed.queued_at = now
        write_session.flush()
        for recipient in pending_recipients:
            values = recipient_template_values(recipient)
            payloads.append(
                OutboundEmail(
                    sender_email=sender_email,
                    sender_name=sender_name,
                    reply_to_email=managed.reply_to_email,
                    recipient_email=recipient.email,
                    subject=render_subject(managed.subject_template or "", values),
                    body_text=render_plain_text(
                        managed.body_text_template or "", values
                    ),
                )
            )
            recipient_ids.append(recipient.id)

    sender = get_email_sender(smtp_config)
    try:
        raw_results = sender.send_batch(payloads)
    except Exception:
        with request.app.state.session_factory.begin() as write_session:
            managed = write_session.scalar(
                select(EmailCampaignRecord).where(
                    EmailCampaignRecord.id == campaign_id,
                    EmailCampaignRecord.created_by == principal.id,
                )
            )
            if managed is not None and managed.status == "sending":
                managed.status = "failed"
        raise
    outcomes = [
        (recipient_id, ok, message_id, error_code)
        for recipient_id, (ok, message_id, error_code) in zip(
            recipient_ids, raw_results, strict=True
        )
    ]

    with request.app.state.session_factory.begin() as write_session:
        service = EmailCampaignService(write_session)
        sent_count, failed_count, final_status = service.record_send_results(
            campaign_id,
            principal.id,
            outcomes,
            provider_name=smtp_config.active_provider or "smtp",
        )
        remaining = (
            write_session.scalar(
                select(func.count(EmailCampaignRecipientRecord.id)).where(
                    EmailCampaignRecipientRecord.campaign_id == campaign_id,
                    EmailCampaignRecipientRecord.status == "pending",
                )
            )
            or 0
        )

    return LaunchResult(
        status=final_status,
        attempted=len(outcomes),
        sent=sent_count,
        failed=failed_count,
        skipped_suppressed=int(suppressed_count),
        remaining_pending=int(remaining),
    )


@router.post("/{campaign_id}/retry-failed")
def retry_failed(
    campaign_id: UUID,
    request: Request,
    principal: UserDep,
) -> RetryFailedResult:
    with request.app.state.session_factory.begin() as session:
        reset_count = _run(
            lambda: EmailCampaignService(session).retry_failed_recipients(
                campaign_id, principal.id
            )
        )
    return RetryFailedResult(reset_count=reset_count)


@router.post("/suppression", status_code=201)
def add_suppression(
    body: SuppressionInput, request: Request, principal: UserDep
) -> dict[str, bool]:
    del principal
    with request.app.state.session_factory.begin() as session:
        inserted = EmailCampaignService(session).add_suppression(body.email, "manual")
    return {"added": inserted}
