from uuid import UUID

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph.state import CompiledStateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from .exceptions import ChatThreadNotFound
from .models import ChatThread
from .repository import ChatThreadRepository
from .schemas import ChatHistoryResponse, ChatMessageResponse


def _message_text(message: HumanMessage | AIMessage) -> str:
    """提取 LangChain 消息的可展示纯文本内容。"""
    text = getattr(message, "text", None)
    if isinstance(text, str) and text:
        return text
    content = getattr(message, "content", "")
    return content if isinstance(content, str) else ""


def _message_image_urls(message: HumanMessage | AIMessage) -> list[str]:
    """提取用户消息附带的定制图案 URL 列表。"""
    if not isinstance(message, HumanMessage):
        return []
    kwargs = getattr(message, "additional_kwargs", None)
    if not isinstance(kwargs, dict):
        return []
    raw_urls = kwargs.get("image_urls")
    if not isinstance(raw_urls, list):
        return []
    return [str(item).strip() for item in raw_urls if isinstance(item, str) and item.strip()]


class ChatThreadService:
    """会话管理与基于 Checkpointer 读取历史消息的业务服务。"""

    def __init__(self, session: AsyncSession, agent: CompiledStateGraph):
        self.session = session
        self.repository = ChatThreadRepository(session)
        self.agent = agent

    async def add(self, user_id: int, title: str) -> ChatThread:
        """为用户创建新会话并提交事务。"""
        async with self.session.begin():
            chat_thread = ChatThread(user_id=user_id, title=title)
            await self.repository.add(chat_thread)
            return chat_thread

    async def list_by_user(self, user_id: int) -> list[ChatThread]:
        """查询当前用户的全部会话。"""
        return await self.repository.list_by_user_id(user_id)

    async def remove(self, user_id: int, thread_id: UUID) -> None:
        """校验归属后同步清理 Checkpointer 记忆快照与会话记录。"""
        async with self.session.begin():
            chat_thread = await self.repository.required_owner(user_id, thread_id)
            if not chat_thread:
                raise ChatThreadNotFound()

            checkpointer = getattr(self.agent, "checkpointer", None)
            if checkpointer is not None and hasattr(checkpointer, "adelete_thread"):
                await checkpointer.adelete_thread(str(thread_id))

            await self.repository.delete(chat_thread)

    async def rename(self, user_id: int, thread_id: UUID, title: str) -> ChatThread:
        """校验归属后重命名会话标题。"""
        async with self.session.begin():
            chat_thread = await self.repository.required_owner(user_id, thread_id)
            if not chat_thread:
                raise ChatThreadNotFound()
            chat_thread.title = title
            await self.session.flush()
            await self.session.refresh(chat_thread)
            return chat_thread

    async def get_chat_history(self, user_id: int, thread_id: UUID) -> ChatHistoryResponse:
        """校验归属后从 LangGraph Checkpointer 快照读取对话消息历史。"""
        chat_thread = await self.repository.required_owner(user_id, thread_id)
        if not chat_thread:
            raise ChatThreadNotFound()

        config = {"configurable": {"thread_id": str(thread_id)}}
        state_snapshot = await self.agent.aget_state(config)
        values = getattr(state_snapshot, "values", None) or {}

        messages: list[ChatMessageResponse] = []
        for message in values.get("messages", []):
            if isinstance(message, HumanMessage):
                role = "user"
            elif isinstance(message, AIMessage):
                if getattr(message, "tool_calls", None):
                    continue
                role = "assistant"
            else:
                continue

            text = _message_text(message)
            image_urls = _message_image_urls(message)
            if text or image_urls:
                messages.append(
                    ChatMessageResponse(
                        role=role,
                        content=text,
                        image_urls=image_urls,
                    )
                )

        return ChatHistoryResponse(thread_id=thread_id, messages=messages)
