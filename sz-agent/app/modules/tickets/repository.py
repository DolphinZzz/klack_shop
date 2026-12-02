from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from .models import CsTicket, CsTicketReply


class TicketRepository:
    """客服工单与回复流水异步仓储。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_ticket(
        self,
        *,
        ticket_no: str,
        user_id: int,
        session_id: UUID | None,
        category: str,
        title: str,
        summary: str | None = None,
        related_order_no: str | None = None,
        status: str = "OPEN",
        last_reply_at: datetime | None = None,
    ) -> CsTicket:
        ticket = CsTicket(
            ticket_no=ticket_no,
            user_id=user_id,
            session_id=session_id,
            category=category,
            title=title,
            summary=summary,
            related_order_no=related_order_no,
            status=status,
            last_reply_at=last_reply_at,
        )
        self.session.add(ticket)
        await self.session.flush()
        return ticket

    async def get_by_id(
        self,
        ticket_id: UUID,
        *,
        with_replies: bool = False,
    ) -> CsTicket | None:
        stmt = select(CsTicket).where(CsTicket.id == ticket_id)
        if with_replies:
            stmt = stmt.options(selectinload(CsTicket.replies)).execution_options(
                populate_existing=True
            )
        return await self.session.scalar(stmt)

    async def get_owned_by_id(
        self,
        user_id: int,
        ticket_id: UUID,
        *,
        with_replies: bool = False,
    ) -> CsTicket | None:
        stmt = select(CsTicket).where(
            CsTicket.id == ticket_id,
            CsTicket.user_id == user_id,
        )
        if with_replies:
            stmt = stmt.options(selectinload(CsTicket.replies)).execution_options(
                populate_existing=True
            )
        return await self.session.scalar(stmt)

    async def find_active_by_session(
        self,
        user_id: int,
        session_id: UUID,
    ) -> CsTicket | None:
        stmt = (
            select(CsTicket)
            .where(
                CsTicket.user_id == user_id,
                CsTicket.session_id == session_id,
                CsTicket.status.in_(("OPEN", "REPLIED")),
            )
            .order_by(CsTicket.created_at.desc())
            .limit(1)
        )
        return await self.session.scalar(stmt)

    async def list_paginated(
        self,
        *,
        user_id: int | None = None,
        status: str | None = None,
        category: str | None = None,
        related_order_no: str | None = None,
        keyword: str | None = None,
        page: int = 1,
        limit: int = 20,
        order_by_user: bool = False,
    ) -> tuple[int, list[CsTicket]]:
        conditions = []
        if user_id is not None:
            conditions.append(CsTicket.user_id == user_id)
        if status:
            conditions.append(CsTicket.status == status)
        if category:
            conditions.append(CsTicket.category == category)
        if related_order_no:
            conditions.append(CsTicket.related_order_no.ilike(f"%{related_order_no}%"))
        if keyword:
            pattern = f"%{keyword}%"
            conditions.append(
                or_(
                    CsTicket.ticket_no.ilike(pattern),
                    CsTicket.title.ilike(pattern),
                    CsTicket.summary.ilike(pattern),
                    CsTicket.related_order_no.ilike(pattern),
                )
            )

        count_stmt = select(func.count()).select_from(CsTicket)
        list_stmt = select(CsTicket)
        if conditions:
            count_stmt = count_stmt.where(*conditions)
            list_stmt = list_stmt.where(*conditions)

        total = int((await self.session.scalar(count_stmt)) or 0)

        if order_by_user:
            order_clauses = (
                func.coalesce(CsTicket.last_reply_at, CsTicket.created_at).desc(),
                CsTicket.created_at.desc(),
            )
        else:
            status_priority = case(
                (CsTicket.status == "OPEN", 0),
                (CsTicket.status == "REPLIED", 1),
                else_=2,
            )
            order_clauses = (
                status_priority.asc(),
                CsTicket.updated_at.desc(),
                CsTicket.created_at.desc(),
            )

        offset = max(page - 1, 0) * limit
        rows = await self.session.scalars(
            list_stmt.order_by(*order_clauses).offset(offset).limit(limit)
        )
        return total, list(rows.all())

    async def add_reply(
        self,
        ticket: CsTicket,
        *,
        sender_type: str,
        sender_id: int,
        sender_name: str | None,
        content: str,
    ) -> CsTicketReply:
        reply = CsTicketReply(
            ticket_id=ticket.id,
            sender_type=sender_type,
            sender_id=sender_id,
            sender_name=sender_name,
            content=content,
        )
        self.session.add(reply)
        await self.session.flush()
        return reply
