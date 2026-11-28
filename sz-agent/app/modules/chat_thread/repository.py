from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import ChatThread


class ChatThreadRepository:
    """客服会话表异步数据访问仓储。"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def add(self, chat_thread: ChatThread) -> None:
        """新增一条会话记录到当前会话上下文。"""
        self.session.add(chat_thread)

    async def list_by_user_id(self, user_id: int) -> list[ChatThread]:
        """按更新时间倒序查询指定用户的会话列表。"""
        threads = await self.session.scalars(
            select(ChatThread)
            .where(ChatThread.user_id == user_id)
            .order_by(
                ChatThread.updated_at.desc(),
                ChatThread.created_at.desc(),
            )
        )
        return list(threads.all())

    async def delete(self, chat_thread: ChatThread) -> None:
        """删除指定的会话记录。"""
        await self.session.delete(chat_thread)

    async def required_owner(self, user_id: int, thread_id: UUID) -> ChatThread | None:
        """校验指定会话是否归属于当前用户，不匹配则返回 None。"""
        return await self.session.scalar(
            select(ChatThread).where(
                ChatThread.id == thread_id,
                ChatThread.user_id == user_id,
            )
        )
