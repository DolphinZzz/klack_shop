from __future__ import annotations

from datetime import datetime, timezone
import secrets
from typing import Any
from uuid import UUID

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph.state import CompiledStateGraph
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.modules.chat.service import extract_pending_interrupt
from app.modules.chat_thread.models import ChatThread

from .exceptions import TicketClosed, TicketNotFound
from .models import CsTicket
from .repository import TicketRepository
from .schemas import (
    AdminTicketDetailResponse,
    SessionMessageReplayResponse,
    TicketDetailResponse,
    TicketPageResponse,
    TicketSummaryResponse,
    VALID_TICKET_CATEGORIES,
    compute_total_pages,
)

logger = get_logger(__name__)


def generate_ticket_no() -> str:
    """生成不超过 32 字符的全局唯一工单编号。"""
    ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    rand_digits = f"{secrets.randbelow(100_000_000):08d}"
    return f"TK{ts}{rand_digits}"


def _message_text(message: Any) -> str:
    text_val = getattr(message, "text", None)
    if isinstance(text_val, str) and text_val:
        return text_val
    content = getattr(message, "content", "")
    return content if isinstance(content, str) else ""


class TicketService:
    """客服工单全生命周期业务服务（支持用户端、管理端及转人工建单）。"""

    def __init__(self, session: AsyncSession, agent: CompiledStateGraph | None = None) -> None:
        self.session = session
        self.repository = TicketRepository(session)
        self.agent = agent

    async def create_or_append_from_handoff(
        self,
        *,
        user_id: int,
        session_id: UUID | None,
        category: str,
        title: str,
        summary: str | None = None,
        related_order_no: str | None = None,
        user_message: str | None = None,
    ) -> tuple[CsTicket, bool]:
        """由转人工节点触发建单：同一会话若已有未关闭工单则追加追问并复位为 OPEN。"""
        now = datetime.now(timezone.utc)
        normalized_category = category if category in VALID_TICKET_CATEGORIES else "other"
        clean_title = (title or "").strip()[:128] or "人工客服咨询工单"
        clean_summary = (summary or "").strip() or None
        clean_order_no = (related_order_no or "").strip()[:64] or None
        clean_user_msg = (user_message or "").strip()

        existing: CsTicket | None = None
        if session_id is not None:
            existing = await self.repository.find_active_by_session(user_id, session_id)

        if existing is not None:
            if clean_user_msg:
                await self.repository.add_reply(
                    existing,
                    sender_type="USER",
                    sender_id=user_id,
                    sender_name=f"用户{user_id}",
                    content=clean_user_msg,
                )
            if existing.status == "REPLIED":
                existing.status = "OPEN"
            if clean_summary and not existing.summary:
                existing.summary = clean_summary
            if clean_order_no and not existing.related_order_no:
                existing.related_order_no = clean_order_no
            existing.last_reply_at = now
            existing.updated_at = now
            await self.session.commit()
            await self.session.refresh(existing)
            return existing, False

        created = await self.repository.create_ticket(
            ticket_no=generate_ticket_no(),
            user_id=user_id,
            session_id=session_id,
            category=normalized_category,
            title=clean_title,
            summary=clean_summary,
            related_order_no=clean_order_no,
            status="OPEN",
            last_reply_at=now if clean_user_msg else None,
        )
        if clean_user_msg:
            await self.repository.add_reply(
                created,
                sender_type="USER",
                sender_id=user_id,
                sender_name=f"用户{user_id}",
                content=clean_user_msg,
            )
        await self.session.commit()
        await self.session.refresh(created)
        return created, True

    async def list_user_tickets(
        self,
        user_id: int,
        *,
        status: str | None = None,
        page: int = 1,
        limit: int = 20,
    ) -> TicketPageResponse:
        total, rows = await self.repository.list_paginated(
            user_id=user_id,
            status=status,
            page=page,
            limit=limit,
            order_by_user=True,
        )
        return TicketPageResponse(
            current=page,
            limit=limit,
            total=total,
            total_page=compute_total_pages(total, limit),
            items=[TicketSummaryResponse.from_orm_model(item) for item in rows],
        )

    async def get_user_ticket_detail(
        self,
        user_id: int,
        ticket_id: UUID,
    ) -> TicketDetailResponse:
        ticket = await self.repository.get_owned_by_id(
            user_id,
            ticket_id,
            with_replies=True,
        )
        if ticket is None:
            raise TicketNotFound()
        return TicketDetailResponse.from_orm_model(ticket)

    async def reply_as_user(
        self,
        user_id: int,
        ticket_id: UUID,
        content: str,
    ) -> TicketDetailResponse:
        ticket = await self.repository.get_owned_by_id(
            user_id,
            ticket_id,
            with_replies=True,
        )
        if ticket is None:
            raise TicketNotFound()
        if ticket.status == "CLOSED":
            raise TicketClosed()

        now = datetime.now(timezone.utc)
        await self.repository.add_reply(
            ticket,
            sender_type="USER",
            sender_id=user_id,
            sender_name=f"用户{user_id}",
            content=content,
        )
        if ticket.status == "REPLIED":
            ticket.status = "OPEN"
        ticket.last_reply_at = now
        ticket.updated_at = now
        await self.session.commit()

        refreshed = await self.repository.get_owned_by_id(
            user_id,
            ticket_id,
            with_replies=True,
        )
        if refreshed is None:
            raise TicketNotFound()
        return TicketDetailResponse.from_orm_model(refreshed)

    async def list_admin_tickets(
        self,
        *,
        status: str | None = None,
        category: str | None = None,
        related_order_no: str | None = None,
        keyword: str | None = None,
        user_id: int | None = None,
        page: int = 1,
        limit: int = 20,
    ) -> TicketPageResponse:
        total, rows = await self.repository.list_paginated(
            user_id=user_id,
            status=status,
            category=category,
            related_order_no=related_order_no,
            keyword=keyword,
            page=page,
            limit=limit,
            order_by_user=False,
        )
        return TicketPageResponse(
            current=page,
            limit=limit,
            total=total,
            total_page=compute_total_pages(total, limit),
            items=[TicketSummaryResponse.from_orm_model(item) for item in rows],
        )

    async def get_admin_ticket_detail(self, ticket_id: UUID) -> AdminTicketDetailResponse:
        ticket = await self.repository.get_by_id(ticket_id, with_replies=True)
        if ticket is None:
            raise TicketNotFound()

        session_messages = await self._load_session_messages(
            ticket.session_id,
            fallback_ts=ticket.created_at,
        )
        return AdminTicketDetailResponse.from_orm_and_messages(ticket, session_messages)

    async def reply_as_admin(
        self,
        ticket_id: UUID,
        *,
        admin_id: int,
        admin_name: str,
        content: str,
        close_ticket: bool = False,
    ) -> TicketDetailResponse:
        ticket = await self.repository.get_by_id(ticket_id, with_replies=True)
        if ticket is None:
            raise TicketNotFound()
        if ticket.status == "CLOSED":
            raise TicketClosed()

        now = datetime.now(timezone.utc)
        await self.repository.add_reply(
            ticket,
            sender_type="ADMIN",
            sender_id=admin_id,
            sender_name=admin_name,
            content=content,
        )
        ticket.status = "CLOSED" if close_ticket else "REPLIED"
        ticket.last_reply_at = now
        ticket.updated_at = now
        if close_ticket:
            ticket.closed_at = now

        await self.session.commit()

        notice_text = (
            f"【人工客服回复】工单 {ticket.ticket_no}：{content}"
            + ("（该工单已处理完成并关闭）" if close_ticket else "（您可在「我的工单」标签页继续追问）")
        )
        await self._sync_notice_to_session(ticket.session_id, notice_text)

        refreshed = await self.repository.get_by_id(ticket_id, with_replies=True)
        if refreshed is None:
            raise TicketNotFound()
        return TicketDetailResponse.from_orm_model(refreshed)

    async def close_as_admin(
        self,
        ticket_id: UUID,
        *,
        admin_id: int,
        admin_name: str,
        reason: str | None = None,
    ) -> TicketDetailResponse:
        ticket = await self.repository.get_by_id(ticket_id, with_replies=True)
        if ticket is None:
            raise TicketNotFound()

        if ticket.status == "CLOSED":
            return TicketDetailResponse.from_orm_model(ticket)

        now = datetime.now(timezone.utc)
        clean_reason = (reason or "").strip()
        if clean_reason:
            await self.repository.add_reply(
                ticket,
                sender_type="SYSTEM",
                sender_id=admin_id,
                sender_name=admin_name,
                content=f"工单已关闭：{clean_reason}",
            )
            ticket.last_reply_at = now

        ticket.status = "CLOSED"
        ticket.closed_at = now
        ticket.updated_at = now
        await self.session.commit()

        notice_text = f"【工单状态通知】您的服务工单 {ticket.ticket_no} 已由人工客服关闭"
        if clean_reason:
            notice_text += f"（原因：{clean_reason}）"
        await self._sync_notice_to_session(ticket.session_id, notice_text)

        refreshed = await self.repository.get_by_id(ticket_id, with_replies=True)
        if refreshed is None:
            raise TicketNotFound()
        return TicketDetailResponse.from_orm_model(refreshed)

    async def _load_session_messages(
        self,
        session_id: UUID | None,
        *,
        fallback_ts: datetime,
    ) -> list[SessionMessageReplayResponse]:
        if session_id is None:
            return []

        replayed: list[SessionMessageReplayResponse] = []
        if self.agent is not None:
            try:
                snapshot = await self.agent.aget_state(
                    {"configurable": {"thread_id": str(session_id)}}
                )
                values = getattr(snapshot, "values", None) or {}
                for idx, message in enumerate(values.get("messages", []), start=1):
                    if isinstance(message, HumanMessage):
                        role = "user"
                    elif isinstance(message, AIMessage):
                        if getattr(message, "tool_calls", None):
                            continue
                        role = "assistant"
                    else:
                        continue
                    msg_text = _message_text(message)
                    if not msg_text:
                        continue
                    replayed.append(
                        SessionMessageReplayResponse(
                            id=f"{session_id}-{idx}",
                            session_id=str(session_id),
                            role=role,
                            content=msg_text,
                            created_at=fallback_ts,
                        )
                    )
            except Exception as exc:
                logger.warning(
                    "从 Checkpointer 读取会话回放失败，尝试回退历史表: session_id=%s err=%s",
                    session_id,
                    exc,
                )

        if replayed:
            return replayed

        # 兼容历史遗留数据：若 Checkpointer 无消息，尝试读取旧 cs_messages 表
        try:
            async with self.session.begin_nested():
                result = await self.session.execute(
                    text(
                        """
                        SELECT id, session_id, role, content, intent, cards_json, citations_json, interrupt_payload, created_at
                        FROM cs_messages
                        WHERE session_id = :session_id
                        ORDER BY created_at ASC
                        """
                    ),
                    {"session_id": str(session_id)},
                )
                rows = result.mappings().all()
        except Exception:
            return []

        legacy_messages: list[SessionMessageReplayResponse] = []
        for row in rows:
            raw_cards = row.get("cards_json")
            raw_citations = row.get("citations_json")
            raw_interrupt = row.get("interrupt_payload")
            legacy_messages.append(
                SessionMessageReplayResponse(
                    id=str(row["id"]),
                    session_id=str(row["session_id"]),
                    role=str(row["role"]),
                    content=str(row["content"]),
                    intent=row.get("intent"),
                    cards=list(raw_cards) if isinstance(raw_cards, list) else [],
                    citations=list(raw_citations) if isinstance(raw_citations, list) else [],
                    interrupt_payload=dict(raw_interrupt)
                    if isinstance(raw_interrupt, dict)
                    else None,
                    created_at=row.get("created_at") or fallback_ts,
                )
            )
        return legacy_messages

    async def _sync_notice_to_session(
        self,
        session_id: UUID | None,
        notice_text: str,
    ) -> None:
        if session_id is None or self.agent is None or not notice_text.strip():
            return
        try:
            thread_exists = await self.session.scalar(
                select(ChatThread.id).where(ChatThread.id == session_id)
            )
            if thread_exists is None:
                return

            config = {"configurable": {"thread_id": str(session_id)}}
            try:
                snapshot = await self.agent.aget_state(config, subgraphs=True)
            except TypeError:
                snapshot = await self.agent.aget_state(config)

            if extract_pending_interrupt(snapshot, session_id) is not None:
                return

            await self.agent.aupdate_state(
                config,
                {"messages": [AIMessage(content=notice_text)]},
            )
        except Exception as exc:
            logger.warning(
                "向关联会话同步工单通知失败（不影响工单提交）: session_id=%s err=%s",
                session_id,
                exc,
            )
