"""Authenticated endpoints for safe campaign drafting and recipient imports."""

from collections.abc import Callable
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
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
    CampaignConflictError,
    CampaignNotFoundError,
    EmailCampaignService,
    render_plain_text,
    render_subject,
)
from src.lead_intelligence.email_campaigns.imports import (
    MAX_IMPORT_BYTES,
    ImportFormatError,
    preview_recipient_file,
)

router = APIRouter(prefix="/api/v1/email-campaigns", tags=["Email campaigns"])
templates_router = APIRouter(prefix="/api/v1/email-templates", tags=["Email campaigns"])

SessionDep = Annotated[Session, Depends(get_session)]
UserDep = Annotated[Principal, Depends(require_user)]


class CampaignCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=120)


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


class CampaignSummary(BaseModel):
    id: UUID
    name: str
    status: str
    recipient_count: int
    lawful_basis_confirmed: bool
    created_at: datetime
    updated_at: datetime


class CampaignDetail(CampaignSummary):
    subject_template: str | None
    body_text_template: str | None


class CampaignList(BaseModel):
    items: list[CampaignSummary]
    limit: int
    offset: int
    has_more: bool


class ImportRowIssue(BaseModel):
    row: int
    message: str


class ImportPreviewResponse(BaseModel):
    total_rows: int
    valid_rows: int
    errors: list[ImportRowIssue]


class ImportResult(BaseModel):
    added: int
    suppressed: int
    skipped_duplicates: int
    invalid_rows: list[ImportRowIssue]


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


def _summary(campaign: EmailCampaignRecord, recipient_count: int) -> CampaignSummary:
    return CampaignSummary(
        id=campaign.id,
        name=campaign.name,
        status=campaign.status,
        recipient_count=recipient_count,
        lawful_basis_confirmed=campaign.lawful_basis_confirmed,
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
) -> CampaignDetail:
    with request.app.state.session_factory.begin() as session:
        campaign = _run(
            lambda: EmailCampaignService(session).create_campaign(
                principal.id, body.name
            )
        )
        return CampaignDetail(
            **_summary(campaign, 0).model_dump(),
            subject_template=campaign.subject_template,
            body_text_template=campaign.body_text_template,
        )


@router.get("/{campaign_id}")
def get_campaign(
    campaign_id: UUID, session: SessionDep, principal: UserDep
) -> CampaignDetail:
    service = EmailCampaignService(session)
    campaign = _run(lambda: service.get_campaign(campaign_id, principal.id))
    count = _recipient_count(session, campaign_id)
    return CampaignDetail(
        **_summary(campaign, count).model_dump(),
        subject_template=campaign.subject_template,
        body_text_template=campaign.body_text_template,
    )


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
        count = _recipient_count(session, campaign_id)
        return CampaignDetail(
            **_summary(campaign, count).model_dump(),
            subject_template=campaign.subject_template,
            body_text_template=campaign.body_text_template,
        )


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
        count = _recipient_count(session, campaign_id)
        return CampaignDetail(
            **_summary(campaign, count).model_dump(),
            subject_template=campaign.subject_template,
            body_text_template=campaign.body_text_template,
        )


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
        values = {
            "business_name": recipient.business_name,
            "country": recipient.country,
            "city": recipient.city,
            "website": recipient.website,
            "contact_person": recipient.contact_person,
        }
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
        count = _recipient_count(session, campaign_id)
        return CampaignDetail(
            **_summary(campaign, count).model_dump(),
            subject_template=campaign.subject_template,
            body_text_template=campaign.body_text_template,
        )


@router.post("/{campaign_id}/launch")
def disabled_launch(
    campaign_id: UUID,
    session: SessionDep,
    principal: UserDep,
) -> None:
    _run(lambda: EmailCampaignService(session).get_campaign(campaign_id, principal.id))
    raise HTTPException(
        status_code=503,
        detail=(
            "Outbound email delivery is disabled until a provider and sender "
            "are approved."
        ),
    )


@router.post("/suppression", status_code=201)
def add_suppression(
    body: SuppressionInput, request: Request, principal: UserDep
) -> dict[str, bool]:
    with request.app.state.session_factory.begin() as session:
        inserted = EmailCampaignService(session).add_suppression(body.email, "manual")
    return {"added": inserted}
