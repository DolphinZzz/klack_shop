from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from fastapi.sse import EventSourceResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.database import get_session
from app.modules.chat_thread.exceptions import ChatThreadNotFound
from app.modules.chat_thread.repository import ChatThreadRepository

from .schema import ChatRequest, ChatResumeRequest
from .service import ChatService, NoPendingInterrupt

router = APIRouter(prefix="/api/v1/chat", tags=["与AI对话接口"])


def get_chat_service(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> ChatService:
    """组装请求级别的流式对话服务实例。"""
    agent = request.app.state.agent
    return ChatService(session, agent)


async def require_pending_interrupt_for_resume(
    request_body: ChatResumeRequest,
    user_id: Annotated[int, Header(alias="x-user-id", gt=0)],
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> ChatResumeRequest:
    """进入 SSE 生成器前校验会话归属与挂起中断是否存在，确保缺失中断返回 409 JSON。"""
    thread = await ChatThreadRepository(session).required_owner(user_id, request_body.thread_id)
    if not thread:
        raise ChatThreadNotFound()
    if await ChatService(session, request.app.state.agent).get_pending_interrupt(request_body.thread_id) is None:
        raise NoPendingInterrupt()
    return request_body


@router.post("", response_class=EventSourceResponse)
async def chat(
    request: ChatRequest,
    user_id: Annotated[int, Header(alias="x-user-id", gt=0)],
    service: ChatService = Depends(get_chat_service),
):
    """触发智能体执行并以 text/event-stream 格式流式返回回答内容。"""
    async for sse in service.chat_stream(user_id, request):
        yield sse


@router.post("/resume", response_class=EventSourceResponse)
async def resume_chat(
    user_id: Annotated[int, Header(alias="x-user-id", gt=0)],
    payload: ChatResumeRequest = Depends(require_pending_interrupt_for_resume),
    service: ChatService = Depends(get_chat_service),
):
    """恢复挂起的下单确认中断并流式返回建单结果与订单卡片。"""
    async for sse in service.resume_stream(user_id, payload):
        yield sse
