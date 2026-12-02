from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    """发起流式对话的请求契约。"""

    thread_id: UUID
    message: str = Field(min_length=1)
    force_ticket: bool = False


class ChatResumeRequest(BaseModel):
    """恢复中断（确认或取消下单草稿）的请求契约。"""

    thread_id: UUID
    action: Literal["confirm", "cancel"]
    address_id: int | str | None = None
    reason: str | None = None
