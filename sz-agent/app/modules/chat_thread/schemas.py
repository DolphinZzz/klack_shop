from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ChatThreadCreate(BaseModel):
    """创建或重命名会话请求契约。"""

    title: str = Field(default="新会话", min_length=1, max_length=200)

    @field_validator("title", mode="before")
    @classmethod
    def normalize_title(cls, value: str) -> str:
        """去除标题首尾空白字符。"""
        return value.strip()


class ChatThreadResponse(BaseModel):
    """会话基本信息响应契约。"""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ChatMessageResponse(BaseModel):
    """单条对话历史消息响应契约。"""

    role: Literal["user", "assistant"]
    content: str
    image_urls: list[str] = Field(default_factory=list)


class ChatHistoryResponse(BaseModel):
    """指定会话历史消息列表响应契约。"""

    thread_id: UUID
    messages: list[ChatMessageResponse]
