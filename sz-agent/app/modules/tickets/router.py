from __future__ import annotations

from typing import Annotated
from urllib.parse import unquote
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.database import get_session
from app.modules.client_compat.router import verify_internal_secret

from .schemas import (
    AdminTicketCloseRequest,
    AdminTicketDetailResponse,
    AdminTicketReplyRequest,
    TicketDetailResponse,
    TicketPageResponse,
    VALID_TICKET_CATEGORIES,
    VALID_TICKET_STATUSES,
)
from .service import TicketService


def parse_ticket_uuid_or_404(raw_id: str) -> UUID:
    try:
        return UUID(raw_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="工单不存在",
        ) from exc


def normalize_ticket_filter(
    value: str | None,
    allowed: frozenset[str],
    *,
    field_name: str,
    uppercase: bool = False,
) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if uppercase:
        cleaned = cleaned.upper()
    else:
        cleaned = cleaned.lower()
    if cleaned not in allowed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"非法的 {field_name} 参数: {value}",
        )
    return cleaned


def decode_admin_name(raw_admin_name: str | None, admin_id: int) -> str:
    if not raw_admin_name:
        return f"客服专员#{admin_id}"
    decoded = unquote(raw_admin_name).strip()
    return decoded or f"客服专员#{admin_id}"


admin_router = APIRouter(
    prefix="/internal/cs/admin/tickets",
    tags=["管理端客服工单管理"],
    dependencies=[Depends(verify_internal_secret)],
)


@admin_router.get("", response_model=TicketPageResponse)
async def list_admin_tickets(
    ticket_status: str | None = Query(default=None, alias="status"),
    category: str | None = Query(default=None),
    related_order_no: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    user_id: int | None = Query(default=None, gt=0),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
) -> TicketPageResponse:
    """管理端客服工单分页查询。"""
    normalized_status = normalize_ticket_filter(
        ticket_status,
        VALID_TICKET_STATUSES,
        field_name="status",
        uppercase=True,
    )
    normalized_category = normalize_ticket_filter(
        category,
        VALID_TICKET_CATEGORIES,
        field_name="category",
    )
    clean_order_no = related_order_no.strip() if related_order_no and related_order_no.strip() else None
    clean_keyword = keyword.strip() if keyword and keyword.strip() else None

    service = TicketService(session)
    return await service.list_admin_tickets(
        status=normalized_status,
        category=normalized_category,
        related_order_no=clean_order_no,
        keyword=clean_keyword,
        user_id=user_id,
        page=page,
        limit=limit,
    )


@admin_router.get("/{ticket_id}", response_model=AdminTicketDetailResponse)
async def get_admin_ticket_detail(
    ticket_id: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> AdminTicketDetailResponse:
    """管理端客服工单详情与关联会话回放。"""
    parsed_id = parse_ticket_uuid_or_404(ticket_id)
    service = TicketService(session, getattr(request.app.state, "agent", None))
    return await service.get_admin_ticket_detail(parsed_id)


@admin_router.post("/{ticket_id}/reply", response_model=TicketDetailResponse)
async def reply_admin_ticket(
    ticket_id: str,
    payload: AdminTicketReplyRequest,
    request: Request,
    admin_id: Annotated[int, Header(alias="X-Admin-Id", gt=0)],
    admin_name: Annotated[str | None, Header(alias="X-Admin-Name")] = None,
    session: AsyncSession = Depends(get_session),
) -> TicketDetailResponse:
    """管理端客服回复工单（可选同时关闭）并同步通知关联会话。"""
    parsed_id = parse_ticket_uuid_or_404(ticket_id)
    resolved_name = decode_admin_name(admin_name, admin_id)
    service = TicketService(session, getattr(request.app.state, "agent", None))
    return await service.reply_as_admin(
        parsed_id,
        admin_id=admin_id,
        admin_name=resolved_name,
        content=payload.content,
        close_ticket=payload.close_ticket,
    )


@admin_router.post("/{ticket_id}/close", response_model=TicketDetailResponse)
async def close_admin_ticket(
    ticket_id: str,
    request: Request,
    admin_id: Annotated[int, Header(alias="X-Admin-Id", gt=0)],
    admin_name: Annotated[str | None, Header(alias="X-Admin-Name")] = None,
    payload: AdminTicketCloseRequest | None = Body(default=None),
    session: AsyncSession = Depends(get_session),
) -> TicketDetailResponse:
    """管理端手动关闭工单（幂等）。"""
    parsed_id = parse_ticket_uuid_or_404(ticket_id)
    resolved_name = decode_admin_name(admin_name, admin_id)
    service = TicketService(session, getattr(request.app.state, "agent", None))
    return await service.close_as_admin(
        parsed_id,
        admin_id=admin_id,
        admin_name=resolved_name,
        reason=payload.reason if payload else None,
    )
