from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import Base, CreateAtMixin, UpdateAtMixin


class CsTicket(Base, CreateAtMixin, UpdateAtMixin):
    """智能客服人工工单主表模型。"""

    __tablename__ = "cs_tickets"
    __table_args__ = (
        Index("idx_cs_tickets_user", "user_id", "created_at"),
        Index("idx_cs_tickets_status", "status", "updated_at"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    ticket_no: Mapped[str] = mapped_column(
        String(32),
        unique=True,
        nullable=False,
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )
    session_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
        index=True,
    )
    category: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="other",
        server_default="other",
    )
    title: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
    )
    summary: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    related_order_no: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="OPEN",
        server_default="OPEN",
    )
    last_reply_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    replies: Mapped[list["CsTicketReply"]] = relationship(
        back_populates="ticket",
        cascade="all, delete-orphan",
        order_by="CsTicketReply.created_at.asc()",
    )


class CsTicketReply(Base, CreateAtMixin):
    """客服工单沟通回复流水表模型。"""

    __tablename__ = "cs_ticket_replies"
    __table_args__ = (Index("idx_cs_ticket_replies_ticket", "ticket_id", "created_at"),)

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    ticket_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("cs_tickets.id", ondelete="CASCADE"),
        nullable=False,
    )
    sender_type: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
    )
    sender_id: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )
    sender_name: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )
    content: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    ticket: Mapped[CsTicket] = relationship(back_populates="replies")
