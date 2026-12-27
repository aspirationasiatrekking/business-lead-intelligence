from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from src.lead_intelligence.api.auth import require_user
from src.lead_intelligence.api.jobs import SessionDep
from src.lead_intelligence.auth.service import Principal
from src.lead_intelligence.database.models import BusinessRecord
from src.lead_intelligence.database.services.lead_groups import LeadGroupService


class LeadGroupInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=1000)


class LeadGroupUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def require_change(self):
        if not self.model_fields_set:
            raise ValueError("Provide at least one field")
        return self


class MembershipInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    business_ids: list[UUID] = Field(min_length=1, max_length=100)


class LeadGroupResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    description: str | None
    created_by: UUID
    created_at: datetime
    updated_at: datetime
    business_count: int = 0


class LeadGroupPage(BaseModel):
    items: list[LeadGroupResponse]
    limit: int
    offset: int
    has_more: bool


class LeadGroupMember(BaseModel):
    id: UUID
    name: str
    website: str | None = None
    city: str | None = None
    country_code: str | None = None


class LeadGroupMembers(BaseModel):
    items: list[LeadGroupMember]
    limit: int
    offset: int
    has_more: bool


router = APIRouter(prefix="/api/v1/lead-groups", tags=["Lead groups"])
business_router = APIRouter(prefix="/api/v1/businesses", tags=["Businesses"])


class StoredBusinessPage(BaseModel):
    items: list[LeadGroupMember]
    limit: int
    offset: int
    has_more: bool


@business_router.get("")
def list_businesses(
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_user)],
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    offset: Annotated[int, Query(ge=0, le=2147483647)] = 0,
) -> StoredBusinessPage:
    records = session.scalars(
        select(BusinessRecord)
        .order_by(BusinessRecord.created_at, BusinessRecord.id)
        .limit(limit + 1)
        .offset(offset)
    ).all()
    items = [
        LeadGroupMember(
            id=record.id,
            name=record.name,
            website=record.website,
            city=record.city,
            country_code=record.country_code,
        )
        for record in records[:limit]
    ]
    return StoredBusinessPage(
        items=items, limit=limit, offset=offset, has_more=len(records) > limit
    )


@router.post("", status_code=201)
def create_group(
    body: LeadGroupInput,
    request: Request,
    principal: Annotated[Principal, Depends(require_user)],
) -> LeadGroupResponse:
    with request.app.state.session_factory.begin() as session:
        group = LeadGroupService(session).create(
            body.name, body.description, principal.id
        )
        return LeadGroupResponse(
            id=group.id,
            name=group.name,
            description=group.description,
            created_by=group.created_by,
            created_at=group.created_at,
            updated_at=group.updated_at,
            business_count=0,
        )


@router.get("")
def list_groups(
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_user)],
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    offset: Annotated[int, Query(ge=0, le=2147483647)] = 0,
) -> LeadGroupPage:
    rows = LeadGroupService(session).list(limit=limit + 1, offset=offset)
    items = [
        LeadGroupResponse(
            id=group.id,
            name=group.name,
            description=group.description,
            created_by=group.created_by,
            created_at=group.created_at,
            updated_at=group.updated_at,
            business_count=count,
        )
        for group, count in rows[:limit]
    ]
    return LeadGroupPage(
        items=items, limit=limit, offset=offset, has_more=len(rows) > limit
    )


@router.get("/{group_id}")
def get_group(
    group_id: UUID,
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_user)],
) -> LeadGroupResponse:
    group = LeadGroupService(session).get(group_id)
    count = LeadGroupService(session).count_members(group_id)
    return LeadGroupResponse(
        id=group.id,
        name=group.name,
        description=group.description,
        created_by=group.created_by,
        created_at=group.created_at,
        updated_at=group.updated_at,
        business_count=count,
    )


@router.patch("/{group_id}")
def update_group(
    group_id: UUID,
    body: LeadGroupUpdate,
    request: Request,
    principal: Annotated[Principal, Depends(require_user)],
) -> LeadGroupResponse:
    with request.app.state.session_factory.begin() as session:
        service = LeadGroupService(session)
        if "name" in body.model_fields_set:
            group = service.update(group_id, name=body.name)
        else:
            group = service.get(group_id)
        if "description" in body.model_fields_set:
            group = (
                service.clear_description(group_id)
                if body.description is None
                else service.update(group_id, description=body.description)
            )
        count = service.count_members(group_id)
        return LeadGroupResponse(
            id=group.id,
            name=group.name,
            description=group.description,
            created_by=group.created_by,
            created_at=group.created_at,
            updated_at=group.updated_at,
            business_count=count,
        )


@router.delete("/{group_id}", status_code=204, response_class=Response)
def delete_group(
    group_id: UUID,
    request: Request,
    principal: Annotated[Principal, Depends(require_user)],
) -> Response:
    with request.app.state.session_factory.begin() as session:
        LeadGroupService(session).delete(group_id)
    return Response(status_code=204)


@router.get("/{group_id}/members")
def list_members(
    group_id: UUID,
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_user)],
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    offset: Annotated[int, Query(ge=0, le=2147483647)] = 0,
) -> LeadGroupMembers:
    service = LeadGroupService(session)
    records = service.list_members(group_id, limit=limit + 1, offset=offset)
    items = [
        LeadGroupMember(
            id=record.id,
            name=record.name,
            website=record.website,
            city=record.city,
            country_code=record.country_code,
        )
        for record in records[:limit]
    ]
    return LeadGroupMembers(
        items=items, limit=limit, offset=offset, has_more=len(records) > limit
    )


@router.post("/{group_id}/members", status_code=204, response_class=Response)
def add_members(
    group_id: UUID,
    body: MembershipInput,
    request: Request,
    principal: Annotated[Principal, Depends(require_user)],
) -> Response:
    with request.app.state.session_factory.begin() as session:
        LeadGroupService(session).add_members(group_id, body.business_ids)
    return Response(status_code=204)


@router.delete("/{group_id}/members", status_code=204, response_class=Response)
def remove_members(
    group_id: UUID,
    body: MembershipInput,
    request: Request,
    principal: Annotated[Principal, Depends(require_user)],
) -> Response:
    with request.app.state.session_factory.begin() as session:
        LeadGroupService(session).remove_members(group_id, body.business_ids)
    return Response(status_code=204)


@router.get("/{group_id}/export", response_class=Response)
def export_group(
    group_id: UUID,
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_user)],
    file_format: Annotated[Literal["csv", "xlsx"], Query(alias="format")] = "xlsx",
) -> Response:
    filename = f"lead-group-{group_id}.{file_format}"
    with TemporaryDirectory(prefix="bli-group-export-") as directory:
        path = Path(directory) / filename
        LeadGroupService(session).export(group_id, str(path), file_format=file_format)
        content = path.read_bytes()
    media_type = (
        "text/csv; charset=utf-8"
        if file_format == "csv"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
