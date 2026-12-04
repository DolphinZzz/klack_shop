from typing import Literal
from urllib.parse import urlparse
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

MAX_IMAGE_URL_LENGTH = 512
MAX_CHAT_IMAGE_COUNT = 3
MAX_CUSTOM_REMARK_LENGTH = 500


def validate_image_url(url: str) -> str:
    """校验定制图片 URL 非空、长度 <= 512 且仅允许 http(s):// 或站内 / 路径。"""
    if not isinstance(url, str):
        raise ValueError("图片 URL 必须为字符串")
    cleaned = url.strip()
    if not cleaned:
        raise ValueError("图片 URL 不能为空")
    if len(cleaned) > MAX_IMAGE_URL_LENGTH:
        raise ValueError(f"图片 URL 长度不能超过 {MAX_IMAGE_URL_LENGTH} 个字符")
    if any(c.isspace() or ord(c) <= 0x20 or ord(c) == 0x7F for c in cleaned):
        raise ValueError("图片 URL 不能包含空白或控制字符")
    if cleaned.startswith("/"):
        if len(cleaned) <= 1 or cleaned.startswith("//") or cleaned.startswith("/\\"):
            raise ValueError("非法的站内图片路径")
        return cleaned
    if cleaned.lower().startswith(("http://", "https://")):
        parsed = urlparse(cleaned)
        try:
            hostname = parsed.hostname
        except ValueError as exc:
            raise ValueError("非法的图片 URL 格式") from exc
        if not hostname or "\\" in parsed.netloc:
            raise ValueError("非法的图片 URL 格式")
        return cleaned
    raise ValueError("图片 URL 必须以 http://、https:// 或 / 开头")


class ChatMessageInput(BaseModel):
    """流式对话请求公共字段与图片附件校验基类。"""

    message: str = ""
    image_urls: list[str] = Field(default_factory=list, max_length=MAX_CHAT_IMAGE_COUNT)
    force_ticket: bool = False

    @field_validator("image_urls")
    @classmethod
    def validate_image_urls(cls, value: list[str]) -> list[str]:
        """校验消息附带的图片 URL 列表。"""
        return [validate_image_url(item) for item in value]

    @model_validator(mode="after")
    def validate_message_or_images(self) -> "ChatMessageInput":
        """要求消息文本或图片附件至少提供一项。"""
        if not self.message.strip() and not self.image_urls:
            raise ValueError("消息内容与图片不能同时为空")
        return self


class ChatRequest(ChatMessageInput):
    """发起流式对话的请求契约。"""

    thread_id: UUID


class ChatResumeInput(BaseModel):
    """恢复下单确认中断的公共字段与定制参数校验基类。"""

    action: Literal["confirm", "cancel"]
    address_id: int | str | None = None
    reason: str | None = None
    custom_image_url: str | None = None
    custom_remark: str | None = None

    @field_validator("custom_image_url")
    @classmethod
    def validate_custom_image_url(cls, value: str | None) -> str | None:
        """校验恢复下单时提交的定制图片 URL。"""
        if value is None:
            return None
        return validate_image_url(value)

    @field_validator("custom_remark")
    @classmethod
    def validate_custom_remark(cls, value: str | None) -> str | None:
        """校验并规范化定制备注：None 表示未传（沿用草稿），空白归一化为 ""（显式清空），上限 500 字。"""
        if value is None:
            return None
        cleaned = value.strip()
        if len(cleaned) > MAX_CUSTOM_REMARK_LENGTH:
            raise ValueError(f"定制备注长度不能超过 {MAX_CUSTOM_REMARK_LENGTH} 个字符")
        return cleaned


class ChatResumeRequest(ChatResumeInput):
    """恢复中断（确认或取消下单草稿）的请求契约。"""

    thread_id: UUID
