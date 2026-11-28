from uuid import UUID

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    """发起流式对话的请求契约。"""

    thread_id: UUID
    message: str = Field(min_length=1)
