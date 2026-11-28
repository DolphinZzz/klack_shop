from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.database import get_session

from .schemas import ChatHistoryResponse, ChatThreadCreate, ChatThreadResponse
from .service import ChatThreadService

router = APIRouter(prefix="/api/v1/chat-threads", tags=["会话管理"])


def get_service(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> ChatThreadService:
    """注入数据库会话与全局编译好的智能体实例。"""
    agent = request.app.state.agent
    return ChatThreadService(session, agent)


@router.post("", response_model=ChatThreadResponse)
async def create_chat_thread(
    request: ChatThreadCreate,
    user_id: Annotated[int, Header(alias="x-user-id", gt=0)],
    service: ChatThreadService = Depends(get_service),
):
    """创建新会话。"""
    return await service.add(user_id, request.title)


@router.get("", response_model=list[ChatThreadResponse])
async def list_chat_threads(
    user_id: Annotated[int, Header(alias="x-user-id", gt=0)],
    service: ChatThreadService = Depends(get_service),
):
    """查询当前用户的会话列表。"""
    return await service.list_by_user(user_id)


@router.delete("/{thread_id}", status_code=204)
async def delete_chat_thread(
    thread_id: UUID,
    user_id: Annotated[int, Header(alias="x-user-id", gt=0)],
    service: ChatThreadService = Depends(get_service),
):
    """删除会话及其关联历史记忆。"""
    await service.remove(user_id, thread_id)


@router.patch("/{thread_id}", response_model=ChatThreadResponse)
async def rename_chat_thread(
    thread_id: UUID,
    request: ChatThreadCreate,
    user_id: Annotated[int, Header(alias="x-user-id", gt=0)],
    service: ChatThreadService = Depends(get_service),
):
    """重命名会话标题。"""
    return await service.rename(user_id, thread_id, request.title)


@router.get("/{thread_id}/messages", response_model=ChatHistoryResponse)
async def get_chat_history(
    thread_id: UUID,
    user_id: Annotated[int, Header(alias="x-user-id", gt=0)],
    service: ChatThreadService = Depends(get_service),
):
    """获取指定会话的历史对话消息列表。"""
    return await service.get_chat_history(user_id, thread_id)
