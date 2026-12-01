import hmac
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Request, status
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.infra.database import get_session
from app.modules.chat.schema import ChatRequest
from app.modules.chat.service import ChatService
from app.modules.chat_thread.exceptions import ChatThreadNotFound
from app.modules.chat_thread.models import ChatThread
from app.modules.chat_thread.repository import ChatThreadRepository
from app.modules.chat_thread.service import ChatThreadService


def verify_internal_secret(
    x_internal_secret: Annotated[str | None, Header(alias="X-Internal-Secret")] = None,
) -> None:
    """使用常量时间比对校验 Java 代理层传入的内网共享密钥。"""
    expected = settings.app.internal_secret
    if not expected or not x_internal_secret:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid internal secret")
    if not hmac.compare_digest(x_internal_secret.encode("utf-8"), expected.encode("utf-8")):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid internal secret")


router = APIRouter(
    prefix="/internal/cs/client",
    tags=["商城前端兼容透传"],
    dependencies=[Depends(verify_internal_secret)],
)


class CreateSessionBody(BaseModel):
    """兼容旧版客户端新建会话的可选请求体。"""

    title: str | None = None


class ClientChatBody(BaseModel):
    """兼容旧版客户端发起流式对话的请求体。"""

    message: str = Field(min_length=1)
    force_ticket: bool = False


def _to_cs_session(thread: ChatThread) -> dict:
    """将 MVP 会话模型转换为商城前端约定的 CsSession 结构。"""
    return {
        "id": str(thread.id),
        "user_id": thread.user_id,
        "title": thread.title,
        "status": "ACTIVE",
        "has_pending_interrupt": False,
        "last_intent": None,
        "last_message_at": thread.updated_at.isoformat() if thread.updated_at else None,
        "created_at": thread.created_at.isoformat(),
        "updated_at": thread.updated_at.isoformat(),
    }


def require_owned_thread_dep():
    """在进入 SSE 生成器之前先校验会话归属权，确保越权时返回标准 404 JSON。"""

    async def _dependency(
        session_id: UUID,
        user_id: Annotated[int, Header(alias="X-User-Id", gt=0)],
        session: AsyncSession = Depends(get_session),
    ) -> ChatThread:
        thread = await ChatThreadRepository(session).required_owner(user_id, session_id)
        if not thread:
            raise ChatThreadNotFound()
        return thread

    return _dependency


@router.get("/sessions")
async def list_sessions_compat(
    user_id: Annotated[int, Header(alias="X-User-Id", gt=0)],
    request: Request,
    limit: int = Query(default=20, ge=1, le=100),
    status: str | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
):
    """查询当前用户的客服会话列表（兼容 sz-pc 前端结构）。"""
    _ = status
    threads = await ChatThreadService(session, request.app.state.agent).list_by_user(user_id)
    return {"items": [_to_cs_session(item) for item in threads[:limit]]}


@router.post("/sessions")
async def create_session_compat(
    user_id: Annotated[int, Header(alias="X-User-Id", gt=0)],
    request: Request,
    payload: CreateSessionBody | None = Body(default=None),
    session: AsyncSession = Depends(get_session),
):
    """创建新客服会话（兼容 sz-pc 前端结构）。"""
    clean_title = (payload.title or "").strip() if payload and payload.title else ""
    created = await ChatThreadService(session, request.app.state.agent).add(
        user_id, clean_title or "新会话"
    )
    return _to_cs_session(created)


@router.delete("/sessions/{session_id}")
async def delete_session_compat(
    session_id: UUID,
    user_id: Annotated[int, Header(alias="X-User-Id", gt=0)],
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """删除指定客服会话及其 Checkpointer 历史记忆（兼容 sz-pc 前端）。"""
    await ChatThreadService(session, request.app.state.agent).remove(user_id, session_id)
    return {"deleted": True, "session_id": str(session_id)}


@router.get("/sessions/{session_id}/messages")
async def list_session_messages_compat(
    session_id: UUID,
    user_id: Annotated[int, Header(alias="X-User-Id", gt=0)],
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """查询指定会话的 Checkpointer 历史消息（兼容 sz-pc 前端结构）。"""
    thread = await ChatThreadRepository(session).required_owner(user_id, session_id)
    if not thread:
        raise ChatThreadNotFound()

    history = await ChatThreadService(session, request.app.state.agent).get_chat_history(
        user_id, session_id
    )
    ts = thread.updated_at.isoformat() if thread.updated_at else thread.created_at.isoformat()
    return {
        "session": _to_cs_session(thread),
        "messages": [
            {
                "id": f"{session_id}-{idx}",
                "session_id": str(session_id),
                "role": msg.role,
                "content": msg.content,
                "intent": None,
                "cards": [],
                "citations": [],
                "interrupt_payload": None,
                "created_at": ts,
            }
            for idx, msg in enumerate(history.messages, start=1)
        ],
        "pending_interrupt": None,
    }


@router.post("/sessions/{session_id}/chat/stream", response_class=EventSourceResponse)
async def chat_stream_compat(
    session_id: UUID,
    payload: ClientChatBody,
    user_id: Annotated[int, Header(alias="X-User-Id", gt=0)],
    request: Request,
    thread: ChatThread = Depends(require_owned_thread_dep()),
    session: AsyncSession = Depends(get_session),
):
    """委托 MVP ChatService 执行流式对话，并映射为前端期待的 meta/token/done SSE 事件。"""
    if thread.title == "新会话":
        stripped = payload.message.strip()
        if stripped:
            first_line = stripped.splitlines()[0][:40].strip()
            if first_line:
                thread.title = first_line
                await session.commit()

    message_id = str(uuid4())
    yield ServerSentEvent(
        data={"session_id": str(session_id), "message_id": message_id, "intent": "chat"},
        event="meta",
    )

    chat_service = ChatService(session, request.app.state.agent)
    async for sse in chat_service.chat_stream(
        user_id, ChatRequest(thread_id=session_id, message=payload.message)
    ):
        if sse.event == "message":
            yield ServerSentEvent(data={"delta": sse.data}, event="token")
        elif sse.event == "done":
            yield ServerSentEvent(
                data={"message_id": message_id, "finish_reason": "stop"},
                event="done",
            )


@router.get("/tickets")
async def list_tickets_compat(
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
):
    """MVP 阶段工单分页占位接口，避免打开前端「我的工单」标签页报 404。"""
    _ = status
    return {
        "current": page,
        "limit": limit,
        "total": 0,
        "total_page": 0,
        "items": [],
    }
