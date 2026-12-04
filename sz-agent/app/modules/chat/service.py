from collections.abc import Mapping
from typing import Any
from uuid import UUID

from fastapi.sse import ServerSentEvent
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.shopping_tools import to_js_safe_id
from app.core.exceptions import ApplicationError
from app.modules.chat_thread.exceptions import ChatThreadNotFound
from app.modules.chat_thread.repository import ChatThreadRepository

from .schema import ChatRequest, ChatResumeRequest


class NoPendingInterrupt(ApplicationError):
    """当前会话没有待确认的下单中断草稿。"""

    status_code = 409
    code = "NO_PENDING_INTERRUPT"
    message = "当前会话没有待确认的下单草稿，可能已过期或被新消息取消"


def _sanitize_draft_ids(draft: Mapping[str, Any]) -> dict[str, Any]:
    """防御性清洗历史中断草稿中的 64 位雪花 ID，避免在旧断点恢复时被 JS 截断。"""
    sanitized = dict(draft)
    for key in ("product_id", "sku_id", "address_id"):
        if key in sanitized and sanitized[key] is not None:
            safe_val = to_js_safe_id(sanitized[key])
            if safe_val is not None:
                sanitized[key] = safe_val

    raw_addresses = sanitized.get("available_addresses")
    if isinstance(raw_addresses, list):
        cleaned_addresses: list[Any] = []
        for addr in raw_addresses:
            if isinstance(addr, Mapping):
                addr_copy = dict(addr)
                if addr_copy.get("id") is not None:
                    safe_addr_id = to_js_safe_id(addr_copy["id"])
                    if safe_addr_id is not None:
                        addr_copy["id"] = safe_addr_id
                cleaned_addresses.append(addr_copy)
            else:
                cleaned_addresses.append(addr)
        sanitized["available_addresses"] = cleaned_addresses
    return sanitized


def extract_pending_interrupt(snapshot: Any, session_id: UUID) -> dict[str, Any] | None:
    """从 LangGraph StateSnapshot（含子图）提取标准 CsInterruptEnvelope。"""
    if snapshot is None:
        return None

    interrupt_objs: list[Any] = []
    top_interrupts = getattr(snapshot, "interrupts", None)
    if top_interrupts:
        interrupt_objs.extend(top_interrupts)

    if not interrupt_objs:
        for task in getattr(snapshot, "tasks", None) or ():
            task_interrupts = getattr(task, "interrupts", None)
            if task_interrupts:
                interrupt_objs.extend(task_interrupts)

    for intr in interrupt_objs:
        value = getattr(intr, "value", intr)
        if not isinstance(value, Mapping):
            continue
        intr_type = value.get("type")
        draft = value.get("draft")
        if intr_type == "order_confirm" and isinstance(draft, Mapping):
            return {
                "interrupt_type": "order_confirm",
                "session_id": str(session_id),
                "payload": _sanitize_draft_ids(draft),
            }
    return None


def _merge_unique_urls(existing: Any, new_urls: list[str]) -> list[str]:
    """按原始上传顺序合并并去重历史与本轮图片 URL。"""
    merged: list[str] = []
    seen: set[str] = set()
    candidates = [*(existing if isinstance(existing, list) else []), *new_urls]
    for raw in candidates:
        if not isinstance(raw, str):
            continue
        cleaned = raw.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            merged.append(cleaned)
    return merged


class ChatService:
    """基于 LangGraph astream_events(v3) 实现 SSE 流式对话、卡片与中断恢复的核心服务。"""

    def __init__(self, session: AsyncSession, agent: CompiledStateGraph):
        self.agent = agent
        self.repository = ChatThreadRepository(session)

    async def get_pending_interrupt(self, thread_id: UUID) -> dict[str, Any] | None:
        """读取指定线程当前挂载的待确认中断载荷。"""
        config = {"configurable": {"thread_id": str(thread_id)}}
        try:
            snapshot = await self.agent.aget_state(config, subgraphs=True)
        except TypeError:
            snapshot = await self.agent.aget_state(config)
        return extract_pending_interrupt(snapshot, thread_id)

    async def _aget_snapshot(self, config: dict[str, Any]):
        try:
            return await self.agent.aget_state(config, subgraphs=True)
        except TypeError:
            return await self.agent.aget_state(config)

    async def _iter_stream_events(self, stream):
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

    async def chat_stream(self, user_id: int, request: ChatRequest):
        """校验会话归属并逐片产出文本、业务卡片与下单中断 SSE 事件流。"""
        # 1. 校验会话是否属于当前用户
        chat_thread = await self.repository.required_owner(user_id, request.thread_id)
        if not chat_thread:
            raise ChatThreadNotFound()

        config = {
            "configurable": {
                "thread_id": str(request.thread_id),
                "user_id": user_id,
            }
        }

        # 2. 若上一轮存在未确认的下单中断，先静默取消旧草稿，确保本轮新消息从 route_node 正常启动
        if await self.get_pending_interrupt(request.thread_id) is not None:
            await self.agent.ainvoke(
                Command(resume={"action": "cancel", "reason": "superseded_by_new_message"}),
                config,
            )

        # 3. 读取历史上传图片并合并去重，组装本轮用户消息后流式执行主图
        snapshot_before = await self._aget_snapshot(config)
        snapshot_values = getattr(snapshot_before, "values", None) or {}
        merged_images = _merge_unique_urls(
            snapshot_values.get("uploaded_custom_images"),
            request.image_urls,
        )

        effective_text = (
            request.message if request.message.strip() else "我已上传定制图案，请帮我确认"
        )
        human_message = (
            HumanMessage(
                content=effective_text,
                additional_kwargs={"image_urls": list(request.image_urls)},
            )
            if request.image_urls
            else HumanMessage(content=effective_text)
        )

        _input: dict[str, Any] = {
            "messages": [human_message],
            "user_id": user_id,
            "force_ticket": request.force_ticket,
            "turn_cards": [],
        }
        if merged_images:
            _input["uploaded_custom_images"] = merged_images

        stream = await self.agent.astream_events(_input, config, version="v3")
        async for sse in self._iter_stream_events(stream):
            yield sse

        # 4. 抽取本轮产出的业务卡片与挂起中断
        snapshot = await self._aget_snapshot(config)
        values = getattr(snapshot, "values", None) or {}
        for card in values.get("turn_cards") or []:
            if isinstance(card, Mapping) and card.get("card_type"):
                yield ServerSentEvent(data=dict(card), event="card")

        pending = extract_pending_interrupt(snapshot, request.thread_id)
        if pending is not None:
            yield ServerSentEvent(data=pending, event="interrupt")
            yield ServerSentEvent(data="INTERRUPTED", event="done")
        else:
            yield ServerSentEvent(data="END", event="done")

    async def resume_stream(self, user_id: int, request: ChatResumeRequest):
        """恢复挂起的下单中断并流式返回建单结果与订单卡片。"""
        chat_thread = await self.repository.required_owner(user_id, request.thread_id)
        if not chat_thread:
            raise ChatThreadNotFound()

        if await self.get_pending_interrupt(request.thread_id) is None:
            raise NoPendingInterrupt()

        config = {
            "configurable": {
                "thread_id": str(request.thread_id),
                "user_id": user_id,
            }
        }
        resume_payload = {
            "action": request.action,
            "address_id": request.address_id,
            "reason": request.reason,
            "custom_image_url": request.custom_image_url,
            "custom_remark": request.custom_remark,
        }
        stream = await self.agent.astream_events(
            Command(resume=resume_payload),
            config,
            version="v3",
        )
        async for sse in self._iter_stream_events(stream):
            yield sse

        snapshot = await self._aget_snapshot(config)
        values = getattr(snapshot, "values", None) or {}
        for card in values.get("turn_cards") or []:
            if isinstance(card, Mapping) and card.get("card_type"):
                yield ServerSentEvent(data=dict(card), event="card")

        yield ServerSentEvent(data="END", event="done")
