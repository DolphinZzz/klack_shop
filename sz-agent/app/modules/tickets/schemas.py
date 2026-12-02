from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator

from .models import CsTicket, CsTicketReply

VALID_TICKET_STATUSES = frozenset({"OPEN", "REPLIED", "CLOSED"})
VALID_TICKET_CATEGORIES = frozenset(
    {"order_issue", "after_sale", "product_consult", "complaint", "other"}
)


def compute_total_pages(total: int, limit: int) -> int:
    if limit <= 0 or total <= 0:
        return 0
    return (total + limit - 1) // limit


def _strip_required_text(value: str, *, field_label: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise ValueError(f"{field_label}不能为空")
    return cleaned


class UserTicketReplyRequest(BaseModel):
    """用户端工单追问请求体。"""

    content: str = Field(min_length=1, max_length=2000)

    @field_validator("content")
    @classmethod
    def validate_content(cls, value: str) -> str:
        return _strip_required_text(value, field_label="追问内容")


class AdminTicketReplyRequest(BaseModel):
    """管理端客服回复工单请求体。"""

    content: str = Field(min_length=1, max_length=4000)
    close_ticket: bool = False

    @field_validator("content")
    @classmethod
    def validate_content(cls, value: str) -> str:
        return _strip_required_text(value, field_label="回复内容")


class AdminTicketCloseRequest(BaseModel):
    """管理端关闭工单可选备注请求体。"""

    reason: str | None = Field(default=None, max_length=500)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class TicketReplyResponse(BaseModel):
    """工单沟通回复流水响应模型。"""

    id: str
    ticket_id: str
    sender_type: str
    sender_id: int
    sender_name: str | None = None
    content: str
    created_at: datetime

    @classmethod
    def from_orm_model(cls, model: CsTicketReply) -> "TicketReplyResponse":
        return cls(
            id=str(model.id),
            ticket_id=str(model.ticket_id),
            sender_type=model.sender_type,
            sender_id=model.sender_id,
            sender_name=model.sender_name,
            content=model.content,
            created_at=model.created_at,
        )


class TicketSummaryResponse(BaseModel):
    """工单摘要响应模型（同时兼容用户端与管理端列表契约）。"""

    id: str
    ticket_no: str
    user_id: int
    session_id: str | None = None
    category: str
    title: str
    summary: str | None = None
    related_order_no: str | None = None
    status: str
    last_reply_at: datetime | None = None
    closed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_orm_model(cls, model: CsTicket) -> "TicketSummaryResponse":
        return cls(
            id=str(model.id),
            ticket_no=model.ticket_no,
            user_id=model.user_id,
            session_id=str(model.session_id) if model.session_id else None,
            category=model.category,
            title=model.title,
            summary=model.summary,
            related_order_no=model.related_order_no,
            status=model.status,
            last_reply_at=model.last_reply_at,
            closed_at=model.closed_at,
            created_at=model.created_at,
            updated_at=model.updated_at,
        )


class TicketDetailResponse(TicketSummaryResponse):
    """工单详情响应模型（含沟通回复时间轴）。"""

    replies: list[TicketReplyResponse] = Field(default_factory=list)

    @classmethod
    def from_orm_model(cls, model: CsTicket) -> "TicketDetailResponse":
        summary = TicketSummaryResponse.from_orm_model(model)
        return cls(
            **summary.model_dump(),
            replies=[TicketReplyResponse.from_orm_model(r) for r in (model.replies or [])],
        )


class SessionMessageReplayResponse(BaseModel):
    """管理端工单关联历史会话消息回放项。"""

    id: str
    session_id: str
    role: str
    content: str
    intent: str | None = None
    cards: list[dict[str, Any]] = Field(default_factory=list)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    interrupt_payload: dict[str, Any] | None = None
    created_at: datetime


class AdminTicketDetailResponse(TicketDetailResponse):
    """管理端工单详情响应模型（在用户详情基础上增加历史会话回放）。"""

    session_messages: list[SessionMessageReplayResponse] = Field(default_factory=list)

    @classmethod
    def from_orm_and_messages(
        cls,
        model: CsTicket,
        session_messages: list[SessionMessageReplayResponse],
    ) -> "AdminTicketDetailResponse":
        detail = TicketDetailResponse.from_orm_model(model)
        return cls(
            **detail.model_dump(),
            session_messages=session_messages,
        )


class TicketPageResponse(BaseModel):
    """工单分页列表响应模型。"""

    current: int
    limit: int
    total: int
    total_page: int
    items: list[TicketSummaryResponse] = Field(default_factory=list)
