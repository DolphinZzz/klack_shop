from __future__ import annotations

import json
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.modules.chat_thread.models  # noqa: F401
import app.rag.models  # noqa: F401
from app.agents.orchestrator import init_customer_agent
from app.agents.recommend_order import SHOPPING_ADVISOR_SYSTEM_PROMPT
from app.agents.schemas import RouteResult
from app.agents.shopping_tools import (
    get_product_detail_and_skus,
    list_hot_and_popular_products,
    list_user_addresses,
    prepare_order_draft,
    search_products,
)
from app.common.models import Base
from app.core.config import settings
from app.infra.database import get_session
from app.infra.mall_client import MallClientError, MallInternalClient
from app.main import app as fastapi_app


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
async def test_mall_internal_client_requests_and_error_handling():
    captured: list[tuple[str, str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append((request.method, request.url.path, request.headers.get("X-Internal-Secret")))
        if request.url.path == "/api/internal/agent/products/recommend":
            return httpx.Response(
                200,
                json={"code": "0000", "message": "OK", "data": [{"id": 101, "productName": "K80 客制化键盘"}]},
            )
        if request.url.path == "/api/internal/agent/products/999":
            return httpx.Response(
                200,
                json={"code": "B1001", "message": "商品不存在", "data": None},
            )
        return httpx.Response(500, json={"code": "C9999", "message": "内部错误"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(base_url="http://127.0.0.1:9991/api", transport=transport) as http_client:
        client = MallInternalClient(
            base_url="http://127.0.0.1:9991/api",
            internal_secret="test-secret",
            client=http_client,
        )
        items = await client.recommend_products(sort="hot", limit=3)
        assert len(items) == 1
        assert items[0]["id"] == 101
        assert captured[0] == ("GET", "/api/internal/agent/products/recommend", "test-secret")

        with pytest.raises(MallClientError) as exc_info:
            await client.get_product_detail(999)
        assert exc_info.value.code == "B1001"
        assert "商品不存在" in exc_info.value.message

        with pytest.raises(MallClientError) as exc_http:
            await client.list_user_addresses(1)
        assert exc_http.value.status_code == 500


@pytest.mark.asyncio
async def test_shopping_tools_and_prepare_order_draft_validations():
    product_detail = {
        "id": 201,
        "productName": "KlackCraft K80 铝坨坨套件",
        "productInfo": "Gasket 结构 / 热插拔",
        "image": "https://img/k80.png",
        "cateId": 12,
        "price": 699.00,
        "otPrice": 799.00,
        "stock": 15,
        "sales": 88,
        "browse": 520,
        "isShow": 1,
        "isDel": 0,
        "isPostage": 0,
        "postage": 12.00,
        "activeFlashSale": False,
        "skus": [
            {"skuId": 3001, "sku": "电泳白 / 静音红轴", "price": 729.00, "stock": 5, "isDefault": 1},
            {"skuId": 3002, "sku": "阳极黑 / 段落茶轴", "price": 699.00, "stock": 0, "isDefault": 0},
        ],
    }
    addresses = [
        {"id": 501, "realName": "张三", "phone": "13800001111", "fullAddress": "上海市浦东新区张江路1号", "isDefault": 1},
        {"id": 502, "realName": "李四", "phone": "13900002222", "fullAddress": "北京市海淀区中关村2号", "isDefault": 0},
    ]

    fake_mall = SimpleNamespace(
        recommend_products=AsyncMock(return_value=[{"id": 201, "productName": "KlackCraft K80", "price": 699}]),
        search_products=AsyncMock(return_value=[{"id": 201, "productName": "KlackCraft K80", "price": 699}]),
        get_product_detail=AsyncMock(return_value=product_detail),
        list_user_addresses=AsyncMock(return_value=addresses),
    )

    with patch("app.agents.shopping_tools.get_mall_client", return_value=fake_mall):
        rec = await list_hot_and_popular_products.ainvoke({"sort_by": "hot", "limit": 3})
        assert rec["ok"] is True
        assert rec["products"][0]["product_name"] == "KlackCraft K80"

        searched = await search_products.ainvoke({"keyword": "键盘", "max_price": 800})
        assert searched["ok"] is True

        detail = await get_product_detail_and_skus.ainvoke({"product_id": 201})
        assert detail["ok"] is True
        assert detail["product"]["can_direct_order"] is True

        cfg = {"configurable": {"user_id": 1001}}
        addr_res = await list_user_addresses.ainvoke({}, config=cfg)
        assert addr_res["has_address"] is True
        assert len(addr_res["addresses"]) == 2

        # 正常生成草稿：729 * 2 + 12 运费 = 1470.00
        draft_res = await prepare_order_draft.ainvoke(
            {"product_id": 201, "sku_id": 3001, "quantity": 2},
            config=cfg,
        )
        assert draft_res["ok"] is True
        draft = draft_res["draft"]
        assert draft["unit_price"] == "729.00"
        assert draft["freight_price"] == "12.00"
        assert draft["total_pay_price"] == "1470.00"
        assert draft["address_id"] == 501
        assert len(draft["available_addresses"]) == 2

        # 库存不足拦截
        no_stock = await prepare_order_draft.ainvoke(
            {"product_id": 201, "sku_id": 3002, "quantity": 1},
            config=cfg,
        )
        assert no_stock["ok"] is False
        assert no_stock["reason"] == "insufficient_stock"

        # 越权地址拦截
        bad_addr = await prepare_order_draft.ainvoke(
            {"product_id": 201, "sku_id": 3001, "quantity": 1, "address_id": 9999},
            config=cfg,
        )
        assert bad_addr["ok"] is False
        assert bad_addr["reason"] == "address_not_found"

        # 秒杀商品拦截
        flash_detail = {**product_detail, "activeFlashSale": True}
        fake_mall.get_product_detail = AsyncMock(return_value=flash_detail)
        flash_res = await prepare_order_draft.ainvoke(
            {"product_id": 201, "sku_id": 3001, "quantity": 1},
            config=cfg,
        )
        assert flash_res["ok"] is False
        assert flash_res["reason"] == "active_flash_sale"

        # 无收货地址拦截
        fake_mall.get_product_detail = AsyncMock(return_value=product_detail)
        fake_mall.list_user_addresses = AsyncMock(return_value=[])
        no_addr = await prepare_order_draft.ainvoke(
            {"product_id": 201, "sku_id": 3001, "quantity": 1},
            config=cfg,
        )
        assert no_addr["ok"] is False
        assert no_addr["reason"] == "no_address"


@pytest.mark.asyncio
async def test_recommend_order_e2e_cards_interrupt_resume_and_supersede(tmp_path):
    """端到端测试：推荐商品卡片 -> 触发下单草稿中断 -> 刷新恢复待确认 -> 确认建单(含幂等键与越权地址防线) -> 新消息覆盖中断。"""
    db_file = tmp_path / "recommend_e2e.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    async def override_get_session():
        async with session_factory() as session:
            yield session

    draft_id_box: dict[str, str] = {}
    turn_mode = {"mode": "recommend"}

    async def _fake_shopping_agent(state, config=None):
        _ = config
        prior = list(state.get("messages") or [])
        if turn_mode["mode"] == "recommend":
            products = [
                {
                    "id": 201,
                    "product_name": "KlackCraft K80",
                    "image": "https://img/k80.png",
                    "price": "699.00",
                    "stock": 15,
                    "sales": 88,
                }
            ]
            return {
                "messages": prior
                + [
                    AIMessage(
                        content="",
                        tool_calls=[{"name": "search_products", "args": {"keyword": "键盘"}, "id": "tc1", "type": "tool_call"}],
                    ),
                    ToolMessage(
                        name="search_products",
                        tool_call_id="tc1",
                        content=json.dumps({"ok": True, "products": products, "count": 1}, ensure_ascii=False),
                    ),
                    AIMessage(content="为您推荐 **KlackCraft K80**（¥699.00，库存 15 件）。"),
                ]
            }

        draft = {
            "draft_id": "draft-idem-001",
            "product_id": 201,
            "product_name": "KlackCraft K80",
            "product_image": "https://img/k80.png",
            "sku_id": 3001,
            "sku_name": "电泳白 / 静音红轴",
            "unit_price": "729.00",
            "quantity": 1,
            "freight_price": "0.00",
            "total_pay_price": "729.00",
            "address_id": 501,
            "receiver_name": "张三",
            "receiver_phone": "13800001111",
            "receiver_address": "上海市浦东新区张江路1号",
            "available_addresses": [
                {"id": 501, "real_name": "张三", "phone": "13800001111", "full_address": "上海市浦东新区张江路1号", "is_default": 1},
                {"id": 502, "real_name": "张三", "phone": "13800001111", "full_address": "北京市朝阳区10号", "is_default": 0},
            ],
        }
        draft_id_box["id"] = draft["draft_id"]
        return {
            "messages": prior
            + [
                AIMessage(
                    content="",
                    tool_calls=[{"name": "prepare_order_draft", "args": {"product_id": 201, "sku_id": 3001}, "id": "tc2", "type": "tool_call"}],
                ),
                ToolMessage(
                    name="prepare_order_draft",
                    tool_call_id="tc2",
                    content=json.dumps({"ok": True, "draft": draft}, ensure_ascii=False),
                ),
                AIMessage(content="已为您准备好下单草稿，请在下方确认卡片核对规格、金额和收货地址后点击「确认下单」。"),
            ]
        }

    fake_mall = SimpleNamespace(
        direct_create_order=AsyncMock(
            return_value={
                "orderNo": "KC202612020001",
                "totalPrice": 729.00,
                "freightPrice": 0.00,
                "payPrice": 729.00,
                "remainingSeconds": 1800,
                "paymentUrl": "/order_payment?orderNo=KC202612020001",
                "paid": 0,
                "status": 0,
            }
        ),
        list_user_addresses=AsyncMock(return_value=[]),
    )

    checkpointer = MemorySaver()
    with (
        patch(
            "app.agents.recommend_order.create_agent",
            return_value=SimpleNamespace(ainvoke=_fake_shopping_agent),
        ),
        patch("app.agents.recommend_order.get_mall_client", return_value=fake_mall),
        patch(
            "app.agents.intent_router.IntentRouter.route_model",
            new=SimpleNamespace(
                invoke=lambda _msgs: RouteResult(intent="recommend_order", reason="商品推荐与下单")
            ),
        ),
    ):
        agent = await init_customer_agent(checkpointer)
        fastapi_app.state.agent = agent
        fastapi_app.dependency_overrides[get_session] = override_get_session

        headers = {"X-Internal-Secret": settings.app.internal_secret, "X-User-Id": "1001"}
        try:
            transport = httpx.ASGITransport(app=fastapi_app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                s_resp = await client.post("/internal/cs/client/sessions", headers=headers, json={})
                assert s_resp.status_code == 200
                sid = s_resp.json()["id"]

                # 1. 无待确认中断时调 resume 必须返回 409
                no_intr = await client.post(
                    f"/internal/cs/client/sessions/{sid}/resume/stream",
                    headers=headers,
                    json={"action": "confirm", "address_id": 501},
                )
                assert no_intr.status_code == 409

                # 2. 推荐商品 -> 输出 product_list 卡片 + stop
                rec_resp = await client.post(
                    f"/internal/cs/client/sessions/{sid}/chat/stream",
                    headers=headers,
                    json={"message": "推荐一款机械键盘"},
                )
                assert rec_resp.status_code == 200
                rec_frames = _parse_sse_json_frames(rec_resp.text)
                card_events = [d for ev, d in rec_frames if ev == "card"]
                assert len(card_events) == 1
                assert card_events[0]["card_type"] == "product_list"
                assert card_events[0]["payload"]["products"][0]["id"] == 201
                assert rec_frames[-1][0] == "done"
                assert rec_frames[-1][1]["finish_reason"] == "stop"

                # 3. 发起购买 -> 生成草稿并挂起 interrupt
                turn_mode["mode"] = "buy"
                buy_resp = await client.post(
                    f"/internal/cs/client/sessions/{sid}/chat/stream",
                    headers=headers,
                    json={"message": "帮我买电泳白静音红轴"},
                )
                assert buy_resp.status_code == 200
                buy_frames = _parse_sse_json_frames(buy_resp.text)
                intr_events = [d for ev, d in buy_frames if ev == "interrupt"]
                assert len(intr_events) == 1
                assert intr_events[0]["interrupt_type"] == "order_confirm"
                assert intr_events[0]["payload"]["draft_id"] == "draft-idem-001"
                assert buy_frames[-1][1]["finish_reason"] == "interrupted"

                # 4. 刷新历史消息：has_pending_interrupt=True 且返回 pending_interrupt
                hist_resp = await client.get(f"/internal/cs/client/sessions/{sid}/messages", headers=headers)
                assert hist_resp.status_code == 200
                hist_data = hist_resp.json()
                assert hist_data["session"]["has_pending_interrupt"] is True
                assert hist_data["pending_interrupt"]["payload"]["draft_id"] == "draft-idem-001"

                # 5. 用户发新消息覆盖旧中断：旧中断静默取消，新消息正常执行
                turn_mode["mode"] = "recommend"
                superseded_resp = await client.post(
                    f"/internal/cs/client/sessions/{sid}/chat/stream",
                    headers=headers,
                    json={"message": "先不买了，再推荐别的"},
                )
                assert superseded_resp.status_code == 200
                sup_frames = _parse_sse_json_frames(superseded_resp.text)
                assert sup_frames[-1][1]["finish_reason"] == "stop"

                # 6. 再次发起购买并确认建单（切换使用 502 地址）
                turn_mode["mode"] = "buy"
                buy2_resp = await client.post(
                    f"/internal/cs/client/sessions/{sid}/chat/stream",
                    headers=headers,
                    json={"message": "还是买这把"},
                )
                assert buy2_resp.status_code == 200

                confirm_resp = await client.post(
                    f"/internal/cs/client/sessions/{sid}/resume/stream",
                    headers=headers,
                    json={"action": "confirm", "address_id": 502},
                )
                assert confirm_resp.status_code == 200
                conf_frames = _parse_sse_json_frames(confirm_resp.text)
                created_cards = [d for ev, d in conf_frames if ev == "card"]
                assert len(created_cards) == 1
                assert created_cards[0]["card_type"] == "order_created"
                assert created_cards[0]["payload"]["order_no"] == "KC202612020001"
                assert created_cards[0]["payload"]["payment_url"] == "/order_payment?orderNo=KC202612020001"

                fake_mall.direct_create_order.assert_awaited_once_with(
                    user_id=1001,
                    product_id=201,
                    sku_id=3001,
                    quantity=1,
                    address_id=502,
                    idempotency_key="draft-idem-001",
                )

                # 7. 确认后再次 resume 应返回 409
                repeat_resume = await client.post(
                    f"/internal/cs/client/sessions/{sid}/resume/stream",
                    headers=headers,
                    json={"action": "confirm", "address_id": 502},
                )
                assert repeat_resume.status_code == 409

                # 8. 越权地址测试：挂起中断后传不属于用户的 address_id=9999，不得调用建单接口
                fake_mall.direct_create_order.reset_mock()
                await client.post(
                    f"/internal/cs/client/sessions/{sid}/chat/stream",
                    headers=headers,
                    json={"message": "再买一把"},
                )
                spoof_resp = await client.post(
                    f"/internal/cs/client/sessions/{sid}/resume/stream",
                    headers=headers,
                    json={"action": "confirm", "address_id": 9999},
                )
                assert spoof_resp.status_code == 200
                spoof_text = "".join(
                    d.get("delta", "") for ev, d in _parse_sse_json_frames(spoof_resp.text) if ev == "token" and isinstance(d, dict)
                )
                assert "无效或不属于当前账户" in spoof_text
                fake_mall.direct_create_order.assert_not_awaited()
        finally:
            fastapi_app.dependency_overrides.clear()
            await engine.dispose()



@pytest.mark.asyncio
async def test_snowflake_address_ids_preserve_precision_and_confirm_order(tmp_path):
    """19 位雪花收货地址 ID 在工具出参、SSE 中断、历史消息与确认建单全链路不得发生精度截断。"""
    snowflake_ids = [
        1653369465118961667,  # 老王
        1653369465118961668,  # 老王1
        1653369465118961669,  # 老李（默认）
    ]
    raw_addresses = [
        {
            "id": str(snowflake_ids[2]),
            "realName": "老李",
            "phone": "15122223333",
            "fullAddress": "湖南省 长沙市 雨花区 鑫源网吧31号机",
            "isDefault": 1,
        },
        {
            "id": str(snowflake_ids[0]),
            "realName": "老王",
            "phone": "15122223333",
            "fullAddress": "湖南省 长沙市 天心区 金盆岭街道xx菜鸟驿站",
            "isDefault": 0,
        },
        {
            "id": str(snowflake_ids[1]),
            "realName": "老王1",
            "phone": "15122223333",
            "fullAddress": "湖南省 长沙市 天心区 金盆岭街道xx菜鸟驿站",
            "isDefault": 0,
        },
    ]
    product_detail = {
        "id": 2,
        "productName": "雷柏 V500PRO 机械键盘",
        "image": "https://img/v500.png",
        "price": 94.45,
        "stock": 100,
        "isShow": 1,
        "isDel": 0,
        "isPostage": 1,
        "postage": 0,
        "activeFlashSale": False,
        "skus": [{"skuId": 221, "sku": "混光黑色版+红轴", "price": 94.45, "stock": 50}],
    }
    fake_mall = SimpleNamespace(
        get_product_detail=AsyncMock(return_value=product_detail),
        list_user_addresses=AsyncMock(return_value=raw_addresses),
        direct_create_order=AsyncMock(
            return_value={
                "orderNo": "KC202612029999",
                "totalPrice": 94.45,
                "freightPrice": 0.00,
                "payPrice": 94.45,
                "remainingSeconds": 1800,
                "paymentUrl": "/order_payment?orderNo=KC202612029999",
                "paid": 0,
                "status": 0,
            }
        ),
    )

    cfg = {"configurable": {"user_id": 5}}
    with patch("app.agents.shopping_tools.get_mall_client", return_value=fake_mall):
        addr_res = await list_user_addresses.ainvoke({}, config=cfg)
        assert addr_res["has_address"] is True
        assert [a["id"] for a in addr_res["addresses"]] == [
            "1653369465118961669",
            "1653369465118961667",
            "1653369465118961668",
        ]

        draft_res = await prepare_order_draft.ainvoke(
            {"product_id": 2, "sku_id": 221, "quantity": 1, "address_id": "1653369465118961667"},
            config=cfg,
        )
        assert draft_res["ok"] is True
        draft = draft_res["draft"]
        assert draft["address_id"] == "1653369465118961667"
        assert isinstance(draft["address_id"], str)
        assert all(isinstance(a["id"], str) for a in draft["available_addresses"])

    db_file = tmp_path / "snowflake_e2e.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    async def override_get_session():
        async with session_factory() as session:
            yield session

    async def _fake_shopping_agent(state, config=None):
        _ = config
        prior = list(state.get("messages") or [])
        return {
            "messages": prior
            + [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "prepare_order_draft",
                            "args": {"product_id": 2, "sku_id": 221, "address_id": "1653369465118961667"},
                            "id": "tc-snow-1",
                            "type": "tool_call",
                        }
                    ],
                ),
                ToolMessage(
                    name="prepare_order_draft",
                    tool_call_id="tc-snow-1",
                    content=json.dumps({"ok": True, "draft": draft}, ensure_ascii=False),
                ),
                AIMessage(content="已按您指定的地址生成待确认下单草稿，请在下方核对并点击「确认创建订单」。"),
            ]
        }

    checkpointer = MemorySaver()
    with (
        patch(
            "app.agents.recommend_order.create_agent",
            return_value=SimpleNamespace(ainvoke=_fake_shopping_agent),
        ),
        patch("app.agents.recommend_order.get_mall_client", return_value=fake_mall),
        patch(
            "app.agents.intent_router.IntentRouter.route_model",
            new=SimpleNamespace(
                invoke=lambda _msgs: RouteResult(intent="recommend_order", reason="雪花地址测试")
            ),
        ),
    ):
        agent = await init_customer_agent(checkpointer)
        fastapi_app.state.agent = agent
        fastapi_app.dependency_overrides[get_session] = override_get_session
        headers = {"X-Internal-Secret": settings.app.internal_secret, "X-User-Id": "5"}
        try:
            transport = httpx.ASGITransport(app=fastapi_app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                s_resp = await client.post("/internal/cs/client/sessions", headers=headers, json={})
                sid = s_resp.json()["id"]

                # 1. 被 JS 截断的错误雪花 ID（结尾变为 700）必须被严格拦截
                buy_bad = await client.post(
                    f"/internal/cs/client/sessions/{sid}/chat/stream",
                    headers=headers,
                    json={"message": "用老王的地址下单"},
                )
                assert buy_bad.status_code == 200
                buy_bad_frames = _parse_sse_json_frames(buy_bad.text)
                intr = [d for ev, d in buy_bad_frames if ev == "interrupt"][0]
                assert intr["payload"]["address_id"] == "1653369465118961667"

                hist_resp = await client.get(f"/internal/cs/client/sessions/{sid}/messages", headers=headers)
                assert hist_resp.json()["pending_interrupt"]["payload"]["address_id"] == "1653369465118961667"

                truncated_resp = await client.post(
                    f"/internal/cs/client/sessions/{sid}/resume/stream",
                    headers=headers,
                    json={"action": "confirm", "address_id": 1653369465118961700},
                )
                assert truncated_resp.status_code == 200
                truncated_text = "".join(
                    d.get("delta", "")
                    for ev, d in _parse_sse_json_frames(truncated_resp.text)
                    if ev == "token" and isinstance(d, dict)
                )
                assert "无效或不属于当前账户" in truncated_text
                fake_mall.direct_create_order.assert_not_awaited()

                # 2. 传入完整字符串雪花 ID：成功创建待支付订单并精确透传 64 位整数给 Java
                buy_ok = await client.post(
                    f"/internal/cs/client/sessions/{sid}/chat/stream",
                    headers=headers,
                    json={"message": "再用老王的地址下单"},
                )
                assert buy_ok.status_code == 200

                confirm_resp = await client.post(
                    f"/internal/cs/client/sessions/{sid}/resume/stream",
                    headers=headers,
                    json={"action": "confirm", "address_id": "1653369465118961667"},
                )
                assert confirm_resp.status_code == 200
                conf_frames = _parse_sse_json_frames(confirm_resp.text)
                cards = [d for ev, d in conf_frames if ev == "card"]
                assert len(cards) == 1
                assert cards[0]["card_type"] == "order_created"
                assert cards[0]["payload"]["order_no"] == "KC202612029999"
                assert cards[0]["payload"]["payment_url"] == "/order_payment?orderNo=KC202612029999"
                assert cards[0]["payload"]["receiver_name"] == "老王"
                conf_text = "".join(
                    d.get("delta", "") for ev, d in conf_frames if ev == "token" and isinstance(d, dict)
                )
                assert "无法代为确认支付" in conf_text

                fake_mall.direct_create_order.assert_awaited_once_with(
                    user_id=5,
                    product_id=2,
                    sku_id=221,
                    quantity=1,
                    address_id=1653369465118961667,
                    idempotency_key=draft["draft_id"],
                )
        finally:
            fastapi_app.dependency_overrides.clear()
            await engine.dispose()


@pytest.mark.asyncio
async def test_no_address_emits_address_required_card_and_redirect_url(tmp_path):
    """用户未设置收货地址时，SSE 流必须返回 address_required 卡片引导跳转至 /user/account/address。"""
    db_file = tmp_path / "no_address_e2e.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    async def override_get_session():
        async with session_factory() as session:
            yield session

    async def _fake_no_address_agent(state, config=None):
        _ = config
        prior = list(state.get("messages") or [])
        return {
            "messages": prior
            + [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "prepare_order_draft",
                            "args": {"product_id": 2, "sku_id": 221},
                            "id": "tc-noaddr",
                            "type": "tool_call",
                        }
                    ],
                ),
                ToolMessage(
                    name="prepare_order_draft",
                    tool_call_id="tc-noaddr",
                    content=json.dumps(
                        {
                            "ok": False,
                            "reason": "no_address",
                            "redirect_url": "/user/account/address",
                            "message": "您当前还没有收货地址，请先前往个人中心地址管理新增收货地址后再下单。",
                        },
                        ensure_ascii=False,
                    ),
                ),
                AIMessage(content="您当前还没有收货地址，正在引导您前往个人中心新增收货地址。"),
            ]
        }

    checkpointer = MemorySaver()
    with (
        patch(
            "app.agents.recommend_order.create_agent",
            return_value=SimpleNamespace(ainvoke=_fake_no_address_agent),
        ),
        patch(
            "app.agents.intent_router.IntentRouter.route_model",
            new=SimpleNamespace(
                invoke=lambda _msgs: RouteResult(intent="recommend_order", reason="无地址下单")
            ),
        ),
    ):
        agent = await init_customer_agent(checkpointer)
        fastapi_app.state.agent = agent
        fastapi_app.dependency_overrides[get_session] = override_get_session
        headers = {"X-Internal-Secret": settings.app.internal_secret, "X-User-Id": "1001"}
        try:
            transport = httpx.ASGITransport(app=fastapi_app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                s_resp = await client.post("/internal/cs/client/sessions", headers=headers, json={})
                sid = s_resp.json()["id"]

                resp = await client.post(
                    f"/internal/cs/client/sessions/{sid}/chat/stream",
                    headers=headers,
                    json={"message": "帮我下单"},
                )
                assert resp.status_code == 200
                frames = _parse_sse_json_frames(resp.text)
                cards = [d for ev, d in frames if ev == "card"]
                assert len(cards) == 1
                assert cards[0]["card_type"] == "address_required"
                assert cards[0]["payload"]["redirect_url"] == "/user/account/address"
                assert cards[0]["payload"]["auto_redirect"] is True
                assert frames[-1][1]["finish_reason"] == "stop"
        finally:
            fastapi_app.dependency_overrides.clear()
            await engine.dispose()


def test_shopping_advisor_prompt_forbids_agent_payment_confirmation():
    """校验导购系统提示词严格禁止 Agent 代为确认支付或误导点击确认即可完成支付。"""
    assert "点击「确认下单」完成支付" not in SHOPPING_ADVISOR_SYSTEM_PROMPT
    assert "只会创建**待支付订单（不会扣款或直接支付）**" in SHOPPING_ADVISOR_SYSTEM_PROMPT
    assert "严禁由智能客服代为确认支付或操作扣款" in SHOPPING_ADVISOR_SYSTEM_PROMPT
    assert "个人中心 - 收货地址" in SHOPPING_ADVISOR_SYSTEM_PROMPT
