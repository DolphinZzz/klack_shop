from fastapi.sse import ServerSentEvent
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph.state import CompiledStateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.chat_thread.exceptions import ChatThreadNotFound
from app.modules.chat_thread.repository import ChatThreadRepository

from .schema import ChatRequest


class ChatService:
    """基于 LangGraph astream_events(v3) 实现 SSE 流式对话的核心服务。"""

    def __init__(self, session: AsyncSession, agent: CompiledStateGraph):
        self.agent = agent
        self.repository = ChatThreadRepository(session)

    async def chat_stream(self, user_id: int, request: ChatRequest):
        """校验会话归属并逐片产出 SSE 事件流。"""
        # 1. 校验会话是否属于当前用户
        chat_thread = await self.repository.required_owner(user_id, request.thread_id)
        if not chat_thread:
            raise ChatThreadNotFound()

        # 2. 组装本轮用户消息与线程配置（实现多轮记忆）
        _input = {"messages": [HumanMessage(content=request.message)]}
        config = {"configurable": {"thread_id": str(request.thread_id)}}

        # 3. 异步流式触发状态图执行（带有 nostream 标签的路由模型会被自动跳过）
        stream = await self.agent.astream_events(_input, config, version="v3")

        # 4. 提取文本增量并通过 ServerSentEvent 实时推送
        async for event in stream:
            if event.get("method") != "messages":
                continue
            data = event["params"]["data"][0]
            if isinstance(data, AIMessage):
                if getattr(data, "tool_calls", None):
                    continue
                text = getattr(data, "text", None) or (
                    data.content if isinstance(data.content, str) else ""
                )
                if text:
                    yield ServerSentEvent(data=text, event="message")
            elif isinstance(data, dict):
                delta = data.get("delta")
                if isinstance(delta, dict) and delta.get("text"):
                    yield ServerSentEvent(data=delta["text"], event="message")

        # 5. 发送结束标记事件
        yield ServerSentEvent(data="END", event="done")
