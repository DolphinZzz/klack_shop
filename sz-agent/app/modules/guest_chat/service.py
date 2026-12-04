from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from fastapi.sse import ServerSentEvent
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langgraph.graph.state import CompiledStateGraph

from .store import GuestChatStore


def _extract_ai_text(message: BaseMessage) -> str:
    """提取无工具调用的 AI 回复纯文本内容。"""
    if isinstance(message, AIMessage) and getattr(message, "tool_calls", None):
        return ""
    text = getattr(message, "text", None)
    if isinstance(text, str) and text:
        return text
    content = getattr(message, "content", "")
    return content if isinstance(content, str) else ""


class GuestChatService:
    """基于 Redis 临时会话存储执行未登录访客无状态对话的业务服务。"""

    def __init__(self, store: GuestChatStore, guest_agent: CompiledStateGraph) -> None:
        self.store = store
        self.guest_agent = guest_agent

    @staticmethod
    def to_cs_session(
        record: Mapping[str, Any],
        *,
        ttl_seconds: int | None = None,
    ) -> dict[str, Any]:
        """将 Redis 中的访客会话记录转换为前端约定的 CsSession 结构。"""
        updated_at = record.get("updated_at") or record.get("created_at")
        return {
            "id": str(record["id"]),
            "user_id": 0,
            "title": record.get("title") or "新会话",
            "status": str(record.get("status") or "ACTIVE"),
            "has_pending_interrupt": False,
            "last_intent": record.get("active_workflow") or None,
            "last_message_at": updated_at,
            "created_at": str(record.get("created_at") or updated_at or ""),
            "updated_at": str(updated_at or ""),
            "is_guest": True,
            "ttl_seconds": ttl_seconds,
        }

    async def list_sessions(self, guest_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
        """列出当前访客未过期的临时会话摘要。"""
        records = await self.store.list_sessions(guest_id, limit=limit)
        return [self.to_cs_session(item) for item in records]

    async def create_session(self, guest_id: str, title: str = "新会话") -> dict[str, Any]:
        """为访客创建新的 Redis 临时会话。"""
        record = await self.store.create_session(guest_id, title=title)
        ttl_seconds = await self.store.get_ttl(guest_id, UUID(str(record["id"])))
        return self.to_cs_session(record, ttl_seconds=ttl_seconds)

    async def delete_session(self, guest_id: str, session_id: UUID) -> None:
        """删除访客指定的 Redis 会话及聊天记录。"""
        await self.store.delete_session(guest_id, session_id)

    async def get_messages_response(self, guest_id: str, session_id: UUID) -> dict[str, Any]:
        """读取访客会话历史消息与缓存的商品/提示卡片。"""
        record = await self.store.get_session(guest_id, session_id)
        ttl_seconds = await self.store.get_ttl(guest_id, session_id)
        sid = str(session_id)
        default_ts = str(record.get("updated_at") or record.get("created_at") or "")
        serialized_messages = [
            {
                "id": str(item.get("id") or f"{sid}-{idx}"),
                "session_id": sid,
                "role": str(item.get("role") or "assistant"),
                "content": str(item.get("content") or ""),
                "image_urls": list(item.get("image_urls") or [])
                if isinstance(item.get("image_urls"), list)
                else [],
                "intent": item.get("intent"),
                "cards": list(item.get("cards") or []) if isinstance(item.get("cards"), list) else [],
                "citations": [],
                "interrupt_payload": None,
                "created_at": str(item.get("created_at") or default_ts),
            }
            for idx, item in enumerate(record.get("messages") or [], start=1)
            if isinstance(item, Mapping)
        ]
        return {
            "session": self.to_cs_session(record, ttl_seconds=ttl_seconds),
            "messages": serialized_messages,
            "pending_interrupt": None,
        }

    async def chat_stream(
        self,
        guest_id: str,
        session_id: UUID,
        message: str,
        *,
        image_urls: list[str] | None = None,
        force_ticket: bool = False,
        message_id: str | None = None,
    ):
        """基于 Redis 历史记录流式运行访客无状态客服图，并回写最新对话与刷新 TTL。"""
        record = await self.store.get_session(guest_id, session_id)

        clean_images = [
            url.strip() for url in (image_urls or []) if isinstance(url, str) and url.strip()
        ]
        if clean_images:
            login_text = (
                "当前为访客模式，上传定制图案和键帽客制化下单需要绑定您的商城账号。"
                "请先登录商城账号后再上传图案或发起定制下单～"
            )
            login_card = {
                "card_type": "login_required",
                "payload": {
                    "redirect_url": "/login",
                    "title": "登录后解锁图片定制与下单",
                    "message": "当前为访客模式，登录商城账号后即可上传定制图案、使用客服代下单及查询个人订单。",
                    "button_text": "立即登录",
                },
            }
            now_iso = datetime.now(timezone.utc).isoformat()
            stored_messages = list(record.get("messages") or [])
            stored_messages.append(
                {
                    "id": str(uuid4()),
                    "role": "user",
                    "content": message,
                    "image_urls": [],
                    "cards": [],
                    "created_at": now_iso,
                }
            )
            stored_messages.append(
                {
                    "id": message_id or str(uuid4()),
                    "role": "assistant",
                    "content": login_text,
                    "image_urls": [],
                    "intent": "custom_keycap_order",
                    "cards": [login_card],
                    "created_at": now_iso,
                }
            )
            record["messages"] = stored_messages
            await self.store.save_session(guest_id, record)

            yield ServerSentEvent(data=login_text, event="message")
            yield ServerSentEvent(data=login_card, event="card")
            yield ServerSentEvent(data="END", event="done")
            return

        if record.get("title") == "新会话":
            stripped = message.strip()
            if stripped:
                first_line = stripped.splitlines()[0][:40].strip()
                if first_line:
                    record["title"] = first_line

        history_messages: list[BaseMessage] = []
        for item in record.get("messages") or []:
            if not isinstance(item, Mapping):
                continue
            role = item.get("role")
            content = str(item.get("content") or "")
            if not content:
                continue
            if role == "user":
                history_messages.append(HumanMessage(content=content))
            elif role == "assistant":
                history_messages.append(AIMessage(content=content))

        history_messages.append(HumanMessage(content=message))

        _input: dict[str, Any] = {
            "messages": history_messages,
            "active_workflow": str(record.get("active_workflow") or ""),
            "previous_workflow": str(record.get("previous_workflow") or ""),
            "chitchat_count": int(record.get("chitchat_count") or 0),
            "is_guest": True,
            "force_ticket": force_ticket,
            "turn_cards": [],
        }
        config = {
            "configurable": {
                "thread_id": f"guest:{guest_id}:{session_id}",
                "guest_id": guest_id,
            }
        }

        assistant_chunks: list[str] = []
        final_values: dict[str, Any] = {}

        stream = await self.guest_agent.astream_events(_input, config, version="v3")
        async for event in stream:
            method = event.get("method")
            params = event.get("params") or {}
            if method == "values":
                namespace = params.get("namespace")
                if not namespace and isinstance(params.get("data"), Mapping):
                    final_values = dict(params["data"])
                continue
            if method != "messages":
                continue

            data = params["data"][0]
            if isinstance(data, AIMessage):
                text = _extract_ai_text(data)
                if text:
                    assistant_chunks.append(text)
                    yield ServerSentEvent(data=text, event="message")
            elif isinstance(data, dict):
                delta = data.get("delta")
                if isinstance(delta, dict) and delta.get("text"):
                    delta_text = str(delta["text"])
                    assistant_chunks.append(delta_text)
                    yield ServerSentEvent(data=delta_text, event="message")

        # 若节点直接返回完整消息而未走 token 流事件，兜底从本轮新增终态消息补发文本
        if not assistant_chunks and final_values:
            new_turn_messages = (final_values.get("messages") or [])[len(history_messages) :]
            for msg in reversed(new_turn_messages):
                if isinstance(msg, AIMessage):
                    fallback_text = _extract_ai_text(msg)
                    if fallback_text:
                        assistant_chunks.append(fallback_text)
                        yield ServerSentEvent(data=fallback_text, event="message")
                        break

        cards: list[dict[str, Any]] = []
        for raw_card in final_values.get("turn_cards") or []:
            if isinstance(raw_card, Mapping) and raw_card.get("card_type"):
                card_dict = dict(raw_card)
                cards.append(card_dict)
                yield ServerSentEvent(data=card_dict, event="card")

        now_iso = datetime.now(timezone.utc).isoformat()
        stored_messages = list(record.get("messages") or [])
        stored_messages.append(
            {
                "id": str(uuid4()),
                "role": "user",
                "content": message,
                "image_urls": [],
                "cards": [],
                "created_at": now_iso,
            }
        )
        assistant_text = "".join(assistant_chunks)
        if assistant_text or cards:
            stored_messages.append(
                {
                    "id": message_id or str(uuid4()),
                    "role": "assistant",
                    "content": assistant_text,
                    "intent": final_values.get("active_workflow") or None,
                    "cards": cards,
                    "created_at": now_iso,
                }
            )

        next_active = str(final_values.get("active_workflow") or "")
        next_previous = str(final_values.get("previous_workflow") or record.get("active_workflow") or "")
        next_chitchat_count = int(final_values.get("chitchat_count") or 0) if next_active == "chitchat" else 0

        record["messages"] = stored_messages
        record["active_workflow"] = next_active
        record["previous_workflow"] = next_previous
        record["chitchat_count"] = next_chitchat_count
        await self.store.save_session(guest_id, record)

        yield ServerSentEvent(data="END", event="done")
