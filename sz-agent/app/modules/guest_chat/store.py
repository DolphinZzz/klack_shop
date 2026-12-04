from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any
from uuid import UUID, uuid4

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import settings
from app.core.exceptions import ApplicationError
from app.core.logging import get_logger
from app.modules.chat_thread.exceptions import ChatThreadNotFound

logger = get_logger(__name__)


class GuestStorageUnavailable(ApplicationError):
    """Redis 访客临时会话存储不可用时抛出的统一异常。"""

    status_code = 503
    code = "GUEST_STORAGE_UNAVAILABLE"
    message = "访客临时会话服务暂不可用，请稍后重试或登录使用"


class GuestChatStore:
    """基于 Redis + TTL 自动过期的未登录访客会话与消息存储。"""

    def __init__(
        self,
        redis_client: Redis,
        *,
        ttl_seconds: int | None = None,
        max_sessions: int | None = None,
        max_messages: int | None = None,
        key_prefix: str | None = None,
    ) -> None:
        self.redis = redis_client
        self.ttl = max(1, ttl_seconds if ttl_seconds is not None else settings.redis.guest_session_ttl_seconds)
        self.max_sessions = max(
            1, max_sessions if max_sessions is not None else settings.redis.guest_max_sessions
        )
        self.max_messages = max(
            2, max_messages if max_messages is not None else settings.redis.guest_max_messages
        )
        self.prefix = (key_prefix or settings.redis.key_prefix).strip(":") or "kada:cs:guest"

    def _index_key(self, guest_id: str) -> str:
        """构造访客会话索引 ZSET 键。"""
        return f"{self.prefix}:{guest_id}:sessions"

    def _session_key(self, guest_id: str, session_id: str | UUID) -> str:
        """构造访客单个会话状态与历史记录 JSON 键。"""
        return f"{self.prefix}:{guest_id}:session:{session_id}"

    async def list_sessions(self, guest_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
        """按最近活跃时间倒序读取访客尚未过期的全部会话，并清理失效索引。"""
        idx_key = self._index_key(guest_id)
        try:
            session_ids = await self.redis.zrevrange(idx_key, 0, -1)
            if not session_ids:
                return []

            await self.redis.expire(idx_key, self.ttl)
            keys = [self._session_key(guest_id, sid) for sid in session_ids]
            raw_values = await self.redis.mget(keys)

            expired_ids: list[str] = []
            records: list[dict[str, Any]] = []
            for sid, raw in zip(session_ids, raw_values):
                if raw is None:
                    expired_ids.append(sid)
                    continue
                try:
                    parsed = json.loads(raw)
                except (TypeError, ValueError):
                    expired_ids.append(sid)
                    continue
                if isinstance(parsed, dict):
                    records.append(parsed)
                else:
                    expired_ids.append(sid)

            if expired_ids:
                await self.redis.zrem(idx_key, *expired_ids)

            records.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
            return records[:limit]
        except RedisError as exc:
            logger.warning("读取 Redis 访客会话列表失败: guest_id=%s err=%s", guest_id, exc)
            raise GuestStorageUnavailable() from exc

    async def create_session(self, guest_id: str, title: str = "新会话") -> dict[str, Any]:
        """创建带 TTL 过期时间的访客临时会话，并控制单访客最大会话数量。"""
        session_id = str(uuid4())
        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()
        now_ts = now_dt.timestamp()
        clean_title = (title or "").strip() or "新会话"

        record: dict[str, Any] = {
            "id": session_id,
            "guest_id": guest_id,
            "title": clean_title,
            "status": "ACTIVE",
            "active_workflow": "",
            "previous_workflow": "",
            "chitchat_count": 0,
            "created_at": now_iso,
            "updated_at": now_iso,
            "messages": [],
        }

        idx_key = self._index_key(guest_id)
        session_key = self._session_key(guest_id, session_id)
        try:
            await self.redis.set(session_key, json.dumps(record, ensure_ascii=False), ex=self.ttl)
            await self.redis.zadd(idx_key, {session_id: now_ts})
            await self.redis.expire(idx_key, self.ttl)

            total = await self.redis.zcard(idx_key)
            if total > self.max_sessions:
                overflow_ids = await self.redis.zrange(idx_key, 0, total - self.max_sessions - 1)
                if overflow_ids:
                    await self.redis.delete(*(self._session_key(guest_id, sid) for sid in overflow_ids))
                    await self.redis.zrem(idx_key, *overflow_ids)
            return record
        except RedisError as exc:
            logger.warning("创建 Redis 访客会话失败: guest_id=%s err=%s", guest_id, exc)
            raise GuestStorageUnavailable() from exc

    async def get_session(self, guest_id: str, session_id: UUID) -> dict[str, Any]:
        """读取访客指定会话详情，存在则刷新滑动 TTL，不存在或已过期则抛出 404。"""
        sid = str(session_id)
        idx_key = self._index_key(guest_id)
        session_key = self._session_key(guest_id, sid)
        try:
            raw = await self.redis.get(session_key)
            if raw is None:
                await self.redis.zrem(idx_key, sid)
                raise ChatThreadNotFound()

            try:
                record = json.loads(raw)
            except (TypeError, ValueError) as exc:
                await self.redis.delete(session_key)
                await self.redis.zrem(idx_key, sid)
                raise ChatThreadNotFound() from exc

            if not isinstance(record, dict):
                raise ChatThreadNotFound()

            # 访问时续期，避免活跃访客在对话中途会话过期
            await self.redis.expire(session_key, self.ttl)
            await self.redis.expire(idx_key, self.ttl)
            return record
        except ChatThreadNotFound:
            raise
        except RedisError as exc:
            logger.warning("读取 Redis 访客会话失败: guest_id=%s sid=%s err=%s", guest_id, sid, exc)
            raise GuestStorageUnavailable() from exc

    async def save_session(self, guest_id: str, record: dict[str, Any]) -> dict[str, Any]:
        """保存更新后的访客会话与历史消息，截断超长消息并刷新 TTL。"""
        sid = str(record["id"])
        now_dt = datetime.now(timezone.utc)
        record["updated_at"] = now_dt.isoformat()

        messages = list(record.get("messages") or [])
        if len(messages) > self.max_messages:
            record["messages"] = messages[-self.max_messages :]

        idx_key = self._index_key(guest_id)
        session_key = self._session_key(guest_id, sid)
        try:
            await self.redis.set(session_key, json.dumps(record, ensure_ascii=False), ex=self.ttl)
            await self.redis.zadd(idx_key, {sid: now_dt.timestamp()})
            await self.redis.expire(idx_key, self.ttl)
            return record
        except RedisError as exc:
            logger.warning("保存 Redis 访客会话失败: guest_id=%s sid=%s err=%s", guest_id, sid, exc)
            raise GuestStorageUnavailable() from exc

    async def delete_session(self, guest_id: str, session_id: UUID) -> None:
        """删除访客指定会话与索引；若会话不存在或已过期则抛出 404。"""
        sid = str(session_id)
        idx_key = self._index_key(guest_id)
        session_key = self._session_key(guest_id, sid)
        try:
            deleted = await self.redis.delete(session_key)
            await self.redis.zrem(idx_key, sid)
            if not deleted:
                raise ChatThreadNotFound()
        except ChatThreadNotFound:
            raise
        except RedisError as exc:
            logger.warning("删除 Redis 访客会话失败: guest_id=%s sid=%s err=%s", guest_id, sid, exc)
            raise GuestStorageUnavailable() from exc

    async def get_ttl(self, guest_id: str, session_id: UUID) -> int | None:
        """查询访客会话在 Redis 中的剩余过期秒数（不存在或无 TTL 返回 None）。"""
        try:
            ttl_val = await self.redis.ttl(self._session_key(guest_id, session_id))
        except RedisError as exc:
            logger.warning("查询 Redis 访客会话 TTL 失败: guest_id=%s err=%s", guest_id, exc)
            return None
        if ttl_val is None or ttl_val < 0:
            return None
        return int(ttl_val)
