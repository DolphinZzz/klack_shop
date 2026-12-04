from dataclasses import dataclass
import hmac
import re
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Request, status
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.orchestrator import init_customer_agent
from app.core.config import settings
from app.infra.database import get_session
from app.infra.redis_client import get_redis_from_request
from app.modules.chat.schema import (
    ChatMessageInput,
    ChatRequest,
    ChatResumeInput,
    ChatResumeRequest,
)
from app.modules.chat.service import ChatService, NoPendingInterrupt
from app.modules.chat_thread.exceptions import ChatThreadNotFound
from app.modules.chat_thread.models import ChatThread
from app.modules.chat_thread.repository import ChatThreadRepository
from app.modules.chat_thread.service import ChatThreadService
from app.modules.guest_chat import GuestChatService, GuestChatStore
from app.modules.tickets.schemas import (
    TicketDetailResponse,
    TicketPageResponse,
    UserTicketReplyRequest,
    VALID_TICKET_STATUSES,
)
from app.modules.tickets.service import TicketService

_GUEST_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{8,64}$")


@dataclass(frozen=True)
class ClientActor:
    """前端透传接口调用方身份：已登录用户或未登录访客。"""

    user_id: int | None = None
    guest_id: str | None = None

    @property
    def is_guest(self) -> bool:
        return self.user_id is None and self.guest_id is not None


def verify_internal_secret(
    x_internal_secret: Annotated[str | None, Header(alias="X-Internal-Secret")] = None,
) -> None:
    """使用常量时间比对校验 Java 代理层传入的内网共享密钥。"""
    expected = settings.app.internal_secret
    if not expected or not x_internal_secret:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid internal secret")
    if not hmac.compare_digest(x_internal_secret.encode("utf-8"), expected.encode("utf-8")):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid internal secret")


def resolve_client_actor(
    x_user_id: Annotated[int | None, Header(alias="X-User-Id")] = None,
    x_guest_id: Annotated[str | None, Header(alias="X-Guest-Id")] = None,
) -> ClientActor:
    """解析并校验调用方身份（优先已登录 X-User-Id，其次访客 X-Guest-Id）。"""
    if x_user_id is not None:
        if x_user_id <= 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="X-User-Id 必须为正整数",
            )
        return ClientActor(user_id=x_user_id)

    if x_guest_id is not None:
        clean_guest = x_guest_id.strip()
        if not clean_guest or not _GUEST_ID_RE.fullmatch(clean_guest):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="非法的访客标识",
            )
        return ClientActor(guest_id=clean_guest)

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="缺少用户或访客身份标识",
    )


async def _get_guest_chat_service(request: Request) -> GuestChatService:
    """构建请求级别的 Redis 访客会话与对话服务实例。"""
    guest_agent = getattr(request.app.state, "guest_agent", None)
    if guest_agent is None:
        guest_agent = await init_customer_agent(None, guest_mode=True)
        request.app.state.guest_agent = guest_agent
    store = GuestChatStore(get_redis_from_request(request))
    return GuestChatService(store, guest_agent)


router = APIRouter(
    prefix="/internal/cs/client",
    tags=["商城前端兼容透传"],
    dependencies=[Depends(verify_internal_secret)],
)


class CreateSessionBody(BaseModel):
    """兼容旧版客户端新建会话的可选请求体。"""

    title: str | None = None


class ClientChatBody(ChatMessageInput):
    """兼容旧版客户端发起流式对话的请求体。"""


class ClientResumeBody(ChatResumeInput):
    """客户端恢复下单确认中断的请求体。"""


def _to_cs_session(thread: ChatThread, *, has_pending_interrupt: bool = False) -> dict:
    """将 MVP 会话模型转换为商城前端约定的 CsSession 结构。"""
    return {
        "id": str(thread.id),
        "user_id": thread.user_id,
        "title": thread.title,
        "status": "ACTIVE",
        "has_pending_interrupt": has_pending_interrupt,
        "last_intent": None,
        "last_message_at": thread.updated_at.isoformat() if thread.updated_at else None,
        "created_at": thread.created_at.isoformat(),
        "updated_at": thread.updated_at.isoformat(),
    }


def require_owned_session_dep():
    """在进入 SSE 生成器之前先校验会话归属权（支持登录用户 PG 与访客 Redis），确保越权/过期返回 404 JSON。"""

    async def _dependency(
        session_id: UUID,
        request: Request,
        actor: ClientActor = Depends(resolve_client_actor),
        session: AsyncSession = Depends(get_session),
    ) -> ChatThread | dict[str, Any]:
        if actor.user_id is not None:
            thread = await ChatThreadRepository(session).required_owner(actor.user_id, session_id)
            if not thread:
                raise ChatThreadNotFound()
            return thread

        assert actor.guest_id is not None
        store = GuestChatStore(get_redis_from_request(request))
        return await store.get_session(actor.guest_id, session_id)

    return _dependency


def require_pending_interrupt_dep():
    """在进入 resume SSE 生成器之前校验会话归属与待确认中断状态，无中断返回 409 JSON。"""

    async def _dependency(
        session_id: UUID,
        user_id: Annotated[int, Header(alias="X-User-Id", gt=0)],
        request: Request,
        session: AsyncSession = Depends(get_session),
    ) -> ChatThread:
        thread = await ChatThreadRepository(session).required_owner(user_id, session_id)
        if not thread:
            raise ChatThreadNotFound()
        pending = await ChatService(session, request.app.state.agent).get_pending_interrupt(session_id)
        if pending is None:
            raise NoPendingInterrupt()
        return thread

    return _dependency


@router.get("/sessions")
async def list_sessions_compat(
    request: Request,
    actor: ClientActor = Depends(resolve_client_actor),
    limit: int = Query(default=20, ge=1, le=100),
    status: str | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
):
    """查询当前用户或访客的客服会话列表（兼容 sz-pc 前端结构）。"""
    _ = status
    if actor.user_id is not None:
        threads = await ChatThreadService(session, request.app.state.agent).list_by_user(actor.user_id)
        return {"items": [_to_cs_session(item) for item in threads[:limit]]}

    assert actor.guest_id is not None
    guest_service = await _get_guest_chat_service(request)
    return {"items": await guest_service.list_sessions(actor.guest_id, limit=limit)}


@router.post("/sessions")
async def create_session_compat(
    request: Request,
    actor: ClientActor = Depends(resolve_client_actor),
    payload: CreateSessionBody | None = Body(default=None),
    session: AsyncSession = Depends(get_session),
):
    """创建新客服会话（已登录写 PostgreSQL，未登录访客写 Redis 并设置 TTL）。"""
    clean_title = (payload.title or "").strip() if payload and payload.title else ""
    if actor.user_id is not None:
        created = await ChatThreadService(session, request.app.state.agent).add(
            actor.user_id, clean_title or "新会话"
        )
        return _to_cs_session(created)

    assert actor.guest_id is not None
    guest_service = await _get_guest_chat_service(request)
    return await guest_service.create_session(actor.guest_id, clean_title or "新会话")


@router.delete("/sessions/{session_id}")
async def delete_session_compat(
    session_id: UUID,
    request: Request,
    actor: ClientActor = Depends(resolve_client_actor),
    session: AsyncSession = Depends(get_session),
):
    """删除指定客服会话及其历史记忆（已登录清理 PG，访客清理 Redis）。"""
    if actor.user_id is not None:
        await ChatThreadService(session, request.app.state.agent).remove(actor.user_id, session_id)
        return {"deleted": True, "session_id": str(session_id)}

    assert actor.guest_id is not None
    guest_service = await _get_guest_chat_service(request)
    await guest_service.delete_session(actor.guest_id, session_id)
    return {"deleted": True, "session_id": str(session_id)}


@router.get("/sessions/{session_id}/messages")
async def list_session_messages_compat(
    session_id: UUID,
    request: Request,
    actor: ClientActor = Depends(resolve_client_actor),
    session: AsyncSession = Depends(get_session),
):
    """查询指定会话的历史消息（兼容 sz-pc 前端结构）。"""
    if actor.user_id is not None:
        thread = await ChatThreadRepository(session).required_owner(actor.user_id, session_id)
        if not thread:
            raise ChatThreadNotFound()

        chat_service = ChatService(session, request.app.state.agent)
        history = await ChatThreadService(session, request.app.state.agent).get_chat_history(
            actor.user_id, session_id
        )
        pending_interrupt = await chat_service.get_pending_interrupt(session_id)
        ts = thread.updated_at.isoformat() if thread.updated_at else thread.created_at.isoformat()
        serialized_messages = [
            {
                "id": f"{session_id}-{idx}",
                "session_id": str(session_id),
                "role": msg.role,
                "content": msg.content,
                "image_urls": list(msg.image_urls),
                "intent": None,
                "cards": [],
                "citations": [],
                "interrupt_payload": None,
                "created_at": ts,
            }
            for idx, msg in enumerate(history.messages, start=1)
        ]
        if pending_interrupt is not None:
            for item in reversed(serialized_messages):
                if item["role"] == "assistant":
                    item["interrupt_payload"] = pending_interrupt
                    break
        return {
            "session": _to_cs_session(thread, has_pending_interrupt=pending_interrupt is not None),
            "messages": serialized_messages,
            "pending_interrupt": pending_interrupt,
        }

    assert actor.guest_id is not None
    guest_service = await _get_guest_chat_service(request)
    return await guest_service.get_messages_response(actor.guest_id, session_id)


@router.post("/sessions/{session_id}/chat/stream", response_class=EventSourceResponse)
async def chat_stream_compat(
    session_id: UUID,
    payload: ClientChatBody,
    request: Request,
    actor: ClientActor = Depends(resolve_client_actor),
    owned_session: ChatThread | dict[str, Any] = Depends(require_owned_session_dep()),
    session: AsyncSession = Depends(get_session),
):
    """执行流式对话（已登录走 ChatService + PG，访客走 GuestChatService + Redis），映射为前端 SSE 事件。"""
    message_id = str(uuid4())
    yield ServerSentEvent(
        data={"session_id": str(session_id), "message_id": message_id, "intent": "chat"},
        event="meta",
    )

    if actor.user_id is not None:
        thread = owned_session
        assert isinstance(thread, ChatThread)
        if thread.title == "新会话":
            stripped = payload.message.strip()
            if stripped:
                first_line = stripped.splitlines()[0][:40].strip()
                if first_line:
                    thread.title = first_line
                    await session.commit()

        chat_service = ChatService(session, request.app.state.agent)
        async for sse in chat_service.chat_stream(
            actor.user_id,
            ChatRequest(
                thread_id=session_id,
                message=payload.message,
                image_urls=payload.image_urls,
                force_ticket=payload.force_ticket,
            ),
        ):
            if sse.event == "message":
                yield ServerSentEvent(data={"delta": sse.data}, event="token")
            elif sse.event == "card":
                yield ServerSentEvent(data=sse.data, event="card")
            elif sse.event == "interrupt":
                yield ServerSentEvent(data=sse.data, event="interrupt")
            elif sse.event == "done":
                finish_reason = "interrupted" if sse.data == "INTERRUPTED" else "stop"
                yield ServerSentEvent(
                    data={"message_id": message_id, "finish_reason": finish_reason},
                    event="done",
                )
        return

    assert actor.guest_id is not None
    guest_service = await _get_guest_chat_service(request)
    async for sse in guest_service.chat_stream(
        actor.guest_id,
        session_id,
        payload.message,
        image_urls=payload.image_urls,
        force_ticket=payload.force_ticket,
        message_id=message_id,
    ):
        if sse.event == "message":
            yield ServerSentEvent(data={"delta": sse.data}, event="token")
        elif sse.event == "card":
            yield ServerSentEvent(data=sse.data, event="card")
        elif sse.event == "done":
            yield ServerSentEvent(
                data={"message_id": message_id, "finish_reason": "stop"},
                event="done",
            )


@router.post("/sessions/{session_id}/resume/stream", response_class=EventSourceResponse)
async def resume_stream_compat(
    session_id: UUID,
    payload: ClientResumeBody,
    user_id: Annotated[int, Header(alias="X-User-Id", gt=0)],
    request: Request,
    _thread: ChatThread = Depends(require_pending_interrupt_dep()),
    session: AsyncSession = Depends(get_session),
):
    """委托 MVP ChatService 恢复挂起的下单中断并映射为前端 SSE 事件流。"""
    message_id = str(uuid4())
    yield ServerSentEvent(
        data={"session_id": str(session_id), "message_id": message_id, "intent": "recommend_order"},
        event="meta",
    )

    chat_service = ChatService(session, request.app.state.agent)
    async for sse in chat_service.resume_stream(
        user_id,
        ChatResumeRequest(
            thread_id=session_id,
            action=payload.action,
            address_id=payload.address_id,
            reason=payload.reason,
            custom_image_url=payload.custom_image_url,
            custom_remark=payload.custom_remark,
        ),
    ):
        if sse.event == "message":
            yield ServerSentEvent(data={"delta": sse.data}, event="token")
        elif sse.event == "card":
            yield ServerSentEvent(data=sse.data, event="card")
        elif sse.event == "interrupt":
            yield ServerSentEvent(data=sse.data, event="interrupt")
        elif sse.event == "done":
            yield ServerSentEvent(
                data={"message_id": message_id, "finish_reason": "stop"},
                event="done",
            )


def _parse_client_ticket_uuid(raw_id: str) -> UUID:
    try:
        return UUID(raw_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="工单不存在",
        ) from exc


@router.get("/tickets", response_model=TicketPageResponse)
async def list_tickets_compat(
    user_id: Annotated[int, Header(alias="X-User-Id", gt=0)],
    ticket_status: str | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
) -> TicketPageResponse:
    """用户端客服工单分页查询。"""
    normalized_status: str | None = None
    if ticket_status is not None and ticket_status.strip():
        normalized_status = ticket_status.strip().upper()
        if normalized_status not in VALID_TICKET_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"非法的 status 参数: {ticket_status}",
            )
    return await TicketService(session).list_user_tickets(
        user_id,
        status=normalized_status,
        page=page,
        limit=limit,
    )


@router.get("/tickets/{ticket_id}", response_model=TicketDetailResponse)
async def get_ticket_detail_compat(
    ticket_id: str,
    user_id: Annotated[int, Header(alias="X-User-Id", gt=0)],
    session: AsyncSession = Depends(get_session),
) -> TicketDetailResponse:
    """用户端查询本人名下的工单详情与回复时间轴。"""
    parsed_id = _parse_client_ticket_uuid(ticket_id)
    return await TicketService(session).get_user_ticket_detail(user_id, parsed_id)


@router.post("/tickets/{ticket_id}/replies", response_model=TicketDetailResponse)
async def reply_ticket_compat(
    ticket_id: str,
    payload: UserTicketReplyRequest,
    user_id: Annotated[int, Header(alias="X-User-Id", gt=0)],
    session: AsyncSession = Depends(get_session),
) -> TicketDetailResponse:
    """用户端对本人未关闭工单补充追问。"""
    parsed_id = _parse_client_ticket_uuid(ticket_id)
    return await TicketService(session).reply_as_user(
        user_id,
        parsed_id,
        payload.content,
    )
