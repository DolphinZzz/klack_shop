from __future__ import annotations

import json
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID

import httpx
import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.modules.chat_thread.models  # noqa: F401
import app.modules.tickets.models  # noqa: F401
import app.rag.models  # noqa: F401
from app.agents.chitchat import MAX_COUNT
from app.agents.orchestrator import init_customer_agent
from app.agents.schemas import RouteResult
from app.agents.shopping_tools import GUEST_SHOPPING_TOOLS
from app.common.models import Base
from app.core.config import settings
from app.infra.database import get_session
from app.main import app as fastapi_app
from app.modules.chat_thread.exceptions import ChatThreadNotFound
from app.modules.guest_chat.store import GuestChatStore


class FakeAsyncRedis:
    """支持键级过期时间与 ZSET 索引操作的轻量内存异步 Redis 替身。"""

    def __init__(self, *, clock=None) -> None:
        self._now = clock or (lambda: self._current_time)
        self._current_time = 1000.0
        self._strings: dict[str, str] = {}
        self._zsets: dict[str, dict[str, float]] = {}
        self._expires_at: dict[str, float] = {}

    def advance(self, seconds: float) -> None:
        """推进模拟时钟，用于确定性验证 TTL 过期淘汰。"""
        self._current_time += seconds

    def _purge_if_expired(self, key: str) -> None:
        exp = self._expires_at.get(key)
        if exp is not None and self._now() >= exp:
            self._strings.pop(key, None)
            self._zsets.pop(key, None)
            self._expires_at.pop(key, None)

    async def ping(self) -> bool:
        return True

    async def aclose(self) -> None:
        return None

    async def get(self, key: str) -> str | None:
        self._purge_if_expired(key)
        return self._strings.get(key)

    async def set(self, key: str, value: str, *, ex: int | None = None) -> bool:
        self._strings[key] = value
        if ex is not None:
            self._expires_at[key] = self._now() + ex
        else:
            self._expires_at.pop(key, None)
        return True

    async def mget(self, keys: list[str]) -> list[str | None]:
        return [await self.get(key) for key in keys]

    async def delete(self, *keys: str) -> int:
        removed = 0
        for key in keys:
            self._purge_if_expired(key)
            existed = key in self._strings or key in self._zsets
            self._strings.pop(key, None)
            self._zsets.pop(key, None)
            self._expires_at.pop(key, None)
            if existed:
                removed += 1
        return removed

    async def expire(self, key: str, seconds: int) -> bool:
        self._purge_if_expired(key)
        if key not in self._strings and key not in self._zsets:
            return False
        self._expires_at[key] = self._now() + seconds
        return True

    async def ttl(self, key: str) -> int:
        self._purge_if_expired(key)
        if key not in self._strings and key not in self._zsets:
            return -2
        exp = self._expires_at.get(key)
        if exp is None:
            return -1
        return max(0, int(round(exp - self._now())))

    async def zadd(self, key: str, mapping: dict[str, float]) -> int:
        self._purge_if_expired(key)
        bucket = self._zsets.setdefault(key, {})
        added = 0
        for member, score in mapping.items():
            if member not in bucket:
                added += 1
            bucket[member] = float(score)
        return added

    async def zrevrange(self, key: str, start: int, end: int) -> list[str]:
        self._purge_if_expired(key)
        bucket = self._zsets.get(key)
        if not bucket:
            return []
        ordered = [m for m, _ in sorted(bucket.items(), key=lambda kv: kv[1], reverse=True)]
        stop = None if end == -1 else end + 1
        return ordered[start:stop]

    async def zrange(self, key: str, start: int, end: int) -> list[str]:
        self._purge_if_expired(key)
        bucket = self._zsets.get(key)
        if not bucket:
            return []
        ordered = [m for m, _ in sorted(bucket.items(), key=lambda kv: kv[1])]
        stop = None if end == -1 else end + 1
        return ordered[start:stop]

    async def zrem(self, key: str, *members: str) -> int:
        self._purge_if_expired(key)
        bucket = self._zsets.get(key)
        if not bucket:
            return 0
        removed = 0
        for member in members:
            if member in bucket:
                del bucket[member]
                removed += 1
        return removed

    async def zcard(self, key: str) -> int:
        self._purge_if_expired(key)
        return len(self._zsets.get(key) or {})


def _parse_sse_json_frames(raw_text: str) -> list[tuple[str, object]]:
    frames: list[tuple[str, object]] = []
    for block in re.split(r"\r?\n\r?\n", raw_text.strip()):
        if not block.strip():
            continue
        ev_name = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                ev_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_lines.append(line.split(":", 1)[1].strip())
        if data_lines:
            raw_data = "\n".join(data_lines)
            try:
                parsed: object = json.loads(raw_data)
            except json.JSONDecodeError:
                parsed = raw_data
            frames.append((ev_name, parsed))
    return frames


@pytest.mark.asyncio
async def test_guest_redis_store_ttl_sliding_renewal_and_expiry():
    """验证访客会话存储写入 TTL、访问续期以及 TTL 到期后自动清除与索引清理。"""
    fake_redis = FakeAsyncRedis()
    store = GuestChatStore(fake_redis, ttl_seconds=120, max_sessions=2, max_messages=4)

    s1 = await store.create_session("guest_ttl_01", "会话1")
    s1_uuid = UUID(s1["id"])
    assert await store.get_ttl("guest_ttl_01", s1_uuid) == 120

    # 时间推进 90 秒后读取一次，应触发滑动续期恢复 120s TTL
    fake_redis.advance(90)
    assert await store.get_ttl("guest_ttl_01", s1_uuid) == 30
    await store.get_session("guest_ttl_01", s1_uuid)
    assert await store.get_ttl("guest_ttl_01", s1_uuid) == 120

    # 创建第 2、3 个会话，超过 max_sessions=2 时应自动淘汰最旧会话 s1
    s2 = await store.create_session("guest_ttl_01", "会话2")
    s3 = await store.create_session("guest_ttl_01", "会话3")
    listed = await store.list_sessions("guest_ttl_01")
    assert {item["id"] for item in listed} == {s2["id"], s3["id"]}
    with pytest.raises(ChatThreadNotFound):
        await store.get_session("guest_ttl_01", s1_uuid)

    # 再推进 125 秒，所有会话 TTL 到期后读取抛 404 且列表自动清空
    fake_redis.advance(125)
    assert await store.list_sessions("guest_ttl_01") == []
    with pytest.raises(ChatThreadNotFound):
        await store.get_session("guest_ttl_01", UUID(s2["id"]))


@pytest.mark.asyncio
async def test_guest_compat_chat_chitchat_product_recommend_and_auth_guards(tmp_path):
    """验证未登录访客：身份鉴权、Redis 历史与闲聊上限、商品推荐保留卡片、禁代下单与禁工单。"""
    # 1. 验证访客商品工具集合绝不包含下单与地址工具
    guest_tool_names = {t.name for t in GUEST_SHOPPING_TOOLS}
    assert guest_tool_names == {
        "list_hot_and_popular_products",
        "search_products",
        "get_product_detail_and_skus",
    }

    db_file = tmp_path / "guest_compat.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    async def override_get_session():
        async with session_factory() as session:
            yield session

    fake_redis = FakeAsyncRedis()
    secret = settings.app.internal_secret
    guest_a_headers = {"X-Internal-Secret": secret, "X-Guest-Id": "guest_alpha_1234"}
    guest_b_headers = {"X-Internal-Secret": secret, "X-Guest-Id": "guest_beta_5678"}

    route_seq = iter(
        [
            RouteResult(intent="chitchat", reason="普通日常聊天"),
            RouteResult(intent="chitchat", reason="普通日常聊天"),
            RouteResult(intent="chitchat", reason="连续第三次闲聊"),
            RouteResult(intent="recommend_order", reason="访客求推荐键盘"),
        ]
    )

    fake_chitchat_llm = GenericFakeChatModel(
        messages=iter(
            [
                AIMessage(content="今天手感不错呀～想看哪类外设？"),
                AIMessage(content="客制化键盘配好轴体确实很解压～"),
                AIMessage(content="不应该第三次命中 LLM"),
            ]
        )
    )

    sample_products = [
        {
            "id": 901,
            "product_name": "KlackCraft G75 三模无线机械键盘",
            "product_info": "Gasket 结构 · 热插拔",
            "image": "https://img/g75.png",
            "cate_id": 1,
            "price": "499.00",
            "ot_price": "599.00",
            "stock": 12,
            "sales": 150,
            "browse": 900,
        }
    ]

    async def fake_guest_shopping_ainvoke(payload, config=None):
        _ = config
        tool_msg = ToolMessage(
            content=json.dumps({"ok": True, "sort_by": "hot", "products": sample_products, "count": 1}),
            name="list_hot_and_popular_products",
            tool_call_id="call_guest_rec_1",
        )
        ai_msg = AIMessage(
            content="为您推荐 **KlackCraft G75 三模无线机械键盘**（¥499.00，当前库存 12 件），访客可先查看详情；如需客服代下单请先登录账号～"
        )
        return {"messages": [*payload["messages"], tool_msg, ai_msg]}

    guest_agent = await init_customer_agent(None, guest_mode=True)
    agent = await init_customer_agent(MemorySaver())
    fastapi_app.state.redis = fake_redis
    fastapi_app.state.agent = agent
    fastapi_app.state.guest_agent = guest_agent
    fastapi_app.dependency_overrides[get_session] = override_get_session

    try:
        transport = httpx.ASGITransport(app=fastapi_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. 身份头部缺失或非法校验
            missing_id = await client.get("/internal/cs/client/sessions", headers={"X-Internal-Secret": secret})
            assert missing_id.status_code == 401
            bad_guest = await client.get(
                "/internal/cs/client/sessions",
                headers={"X-Internal-Secret": secret, "X-Guest-Id": "bad"},
            )
            assert bad_guest.status_code == 400

            # 2. 创建访客会话（数据写入 Redis 且带 TTL，不写 PostgreSQL）
            create_resp = await client.post("/internal/cs/client/sessions", headers=guest_a_headers, json={})
            assert create_resp.status_code == 200
            created = create_resp.json()
            sid = created["id"]
            assert created["is_guest"] is True
            assert created["user_id"] == 0
            assert created["ttl_seconds"] > 0

            # 3. 跨访客隔离（Guest B 访问/流式/删除 Guest A 会话必须 404）
            assert (
                await client.get(f"/internal/cs/client/sessions/{sid}/messages", headers=guest_b_headers)
            ).status_code == 404
            assert (
                await client.post(
                    f"/internal/cs/client/sessions/{sid}/chat/stream",
                    headers=guest_b_headers,
                    json={"message": "你好"},
                )
            ).status_code == 404
            assert (
                await client.delete(f"/internal/cs/client/sessions/{sid}", headers=guest_b_headers)
            ).status_code == 404

            # 4. 寒暄快路径（不调用 LLM）
            hi_resp = await client.post(
                f"/internal/cs/client/sessions/{sid}/chat/stream",
                headers=guest_a_headers,
                json={"message": "你好"},
            )
            assert hi_resp.status_code == 200
            hi_frames = _parse_sse_json_frames(hi_resp.text)
            assert "咔嗒造物" in "".join(
                d.get("delta", "") for ev, d in hi_frames if ev == "token" and isinstance(d, dict)
            )
            assert hi_frames[-1][1]["finish_reason"] == "stop"

            # 5. 连续闲聊 3 轮：验证 chitchat_count 在 Redis 中持久传递，第 3 轮触发 MAX_COUNT=2 上限引导
            with (
                patch("app.agents.chitchat.ChitChatWorkflow.model", new=fake_chitchat_llm),
                patch("app.agents.orchestrator.router.route", side_effect=lambda _q, _c: next(route_seq)),
            ):
                for _ in range(MAX_COUNT):
                    r = await client.post(
                        f"/internal/cs/client/sessions/{sid}/chat/stream",
                        headers=guest_a_headers,
                        json={"message": "随便聊聊心情"},
                    )
                    assert r.status_code == 200

                r_cap = await client.post(
                    f"/internal/cs/client/sessions/{sid}/chat/stream",
                    headers=guest_a_headers,
                    json={"message": "继续聊聊"},
                )
                assert r_cap.status_code == 200
                cap_text = "".join(
                    d.get("delta", "")
                    for ev, d in _parse_sse_json_frames(r_cap.text)
                    if ev == "token" and isinstance(d, dict)
                )
                assert "外设选购推荐" in cap_text

            # 6. 访客商品推荐：正常返回 product_list 卡片且绝不生成下单确认中断
            with (
                patch(
                    "app.agents.orchestrator.router.route",
                    return_value=RouteResult(intent="recommend_order", reason="推荐游戏机械键盘"),
                ),
                patch("app.agents.recommend_order.create_agent") as mock_create_agent,
            ):
                mock_agent = SimpleNamespace(ainvoke=AsyncMock(side_effect=fake_guest_shopping_ainvoke))
                mock_create_agent.return_value = mock_agent
                fresh_guest_agent = await init_customer_agent(None, guest_mode=True)
                fastapi_app.state.guest_agent = fresh_guest_agent

                rec_resp = await client.post(
                    f"/internal/cs/client/sessions/{sid}/chat/stream",
                    headers=guest_a_headers,
                    json={"message": "推荐一款打游戏用的机械键盘"},
                )
                assert rec_resp.status_code == 200
                rec_frames = _parse_sse_json_frames(rec_resp.text)
                assert not any(ev == "interrupt" for ev, _ in rec_frames)
                rec_cards = [d for ev, d in rec_frames if ev == "card"]
                assert len(rec_cards) == 1
                assert rec_cards[0]["card_type"] == "product_list"
                assert rec_cards[0]["payload"]["products"][0]["product_name"] == "KlackCraft G75 三模无线机械键盘"

                # 7. 访客触发转人工工单：返回友好提示 + login_required 卡片，不创建工单
                handoff_resp = await client.post(
                    f"/internal/cs/client/sessions/{sid}/chat/stream",
                    headers=guest_a_headers,
                    json={"message": "转人工", "force_ticket": True},
                )
                assert handoff_resp.status_code == 200
                handoff_frames = _parse_sse_json_frames(handoff_resp.text)
                handoff_cards = [d for ev, d in handoff_frames if ev == "card"]
                assert len(handoff_cards) == 1
                assert handoff_cards[0]["card_type"] == "login_required"
                handoff_text = "".join(
                    d.get("delta", "")
                    for ev, d in handoff_frames
                    if ev == "token" and isinstance(d, dict)
                )
                assert "登录商城账号" in handoff_text

            # 8. 刷新访客会话消息列表，卡片与对话记录均保留自 Redis
            hist_resp = await client.get(
                f"/internal/cs/client/sessions/{sid}/messages",
                headers=guest_a_headers,
            )
            assert hist_resp.status_code == 200
            hist_data = hist_resp.json()
            assert hist_data["pending_interrupt"] is None
            assert hist_data["session"]["title"] == "你好"
            assert any(
                c.get("card_type") == "product_list"
                for m in hist_data["messages"]
                for c in (m.get("cards") or [])
            )

            # 9. 访客无 X-User-Id 不能调用 resume/stream 与 tickets 接口
            assert (
                await client.post(
                    f"/internal/cs/client/sessions/{sid}/resume/stream",
                    headers=guest_a_headers,
                    json={"action": "confirm"},
                )
            ).status_code == 422
            assert (
                await client.get("/internal/cs/client/tickets", headers=guest_a_headers)
            ).status_code == 422

            # 10. 删除访客会话并校验 Redis 已清理
            del_resp = await client.delete(
                f"/internal/cs/client/sessions/{sid}",
                headers=guest_a_headers,
            )
            assert del_resp.status_code == 200
            assert (
                await client.get(f"/internal/cs/client/sessions/{sid}/messages", headers=guest_a_headers)
            ).status_code == 404
    finally:
        fastapi_app.state.redis = None
        fastapi_app.state.guest_agent = None
        fastapi_app.dependency_overrides.clear()
        await engine.dispose()
