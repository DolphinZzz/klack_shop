from __future__ import annotations

import json
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.modules.chat_thread.models  # noqa: F401
import app.rag.models  # noqa: F401
from app.agents.custom_keycap_order import init_custom_keycap_order_agent
from app.agents.intent_router import router as global_router
from app.agents.orchestrator import init_customer_agent, route_node
from app.agents.schemas import RouteResult
from app.agents.shopping_tools import (
    CUSTOM_ORDER_TOOLS,
    GUEST_CUSTOM_ORDER_TOOLS,
    get_product_detail_and_skus,
    list_customizable_products,
    prepare_custom_order_draft,
    prepare_order_draft,
)
from app.common.models import Base
from app.core.config import settings
from app.infra.database import get_session
from app.infra.mall_client import MallInternalClient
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
async def test_mall_client_list_customizable_and_direct_create_custom_fields():
    """验证 MallInternalClient 支持查询可定制商品列表及在 direct_create_order 透传定制图案与备注。"""
    captured: list[tuple[str, str, dict | None, dict | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8")) if request.content else None
        captured.append((request.method, request.url.path, dict(request.url.params), body))
        if request.url.path == "/api/internal/agent/products/customizable":
            return httpx.Response(
                200,
                json={
                    "code": "0000",
                    "message": "OK",
                    "data": [{"id": 201, "productName": "KlackCraft K80", "hasCustomizableSku": 1}],
                },
            )
        if request.url.path == "/api/internal/agent/users/1001/orders/direct-create":
            return httpx.Response(
                200,
                json={
                    "code": "0000",
                    "message": "OK",
                    "data": {"orderNo": "KC202612040001", "payPrice": 799.00, "remainingSeconds": 1800},
                },
            )
        return httpx.Response(404, json={"code": "404", "message": "not found"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(base_url="http://127.0.0.1:9991/api", transport=transport) as http_client:
        client = MallInternalClient(
            base_url="http://127.0.0.1:9991/api",
            internal_secret="test-secret",
            client=http_client,
        )

        items = await client.list_customizable_products(keyword="K80", limit=4)
        assert len(items) == 1
        assert items[0]["id"] == 201
        assert captured[0][0] == "GET"
        assert captured[0][1] == "/api/internal/agent/products/customizable"
        assert captured[0][2] == {"limit": "4", "keyword": "K80"}

        order_res = await client.direct_create_order(
            user_id=1001,
            product_id=201,
            sku_id=3001,
            quantity=1,
            address_id=501,
            idempotency_key="idem-custom-1",
            custom_image_url="/oss/custom_keycap/dragon.png",
            custom_remark="空格键居中印刷",
        )
        assert order_res["orderNo"] == "KC202612040001"
        assert captured[1][3] == {
            "productId": 201,
            "skuId": 3001,
            "quantity": 1,
            "addressId": 501,
            "idempotencyKey": "idem-custom-1",
            "customImageUrl": "/oss/custom_keycap/dragon.png",
            "customRemark": "空格键居中印刷",
        }


@pytest.mark.asyncio
async def test_shopping_tools_custom_fields_and_prepare_draft_guards():
    """验证定制工具集合、user_id 隐藏、camelCase 归一化、prepare_custom_order_draft 与 prepare_order_draft 互斥守卫。"""
    assert [t.name for t in CUSTOM_ORDER_TOOLS] == [
        "list_customizable_products",
        "get_product_detail_and_skus",
        "list_user_addresses",
        "prepare_custom_order_draft",
    ]
    assert [t.name for t in GUEST_CUSTOM_ORDER_TOOLS] == [
        "list_customizable_products",
        "get_product_detail_and_skus",
    ]
    for tool_obj in (*CUSTOM_ORDER_TOOLS, *GUEST_CUSTOM_ORDER_TOOLS):
        assert "user_id" not in tool_obj.args

    product_detail = {
        "id": 201,
        "productName": "KlackCraft K80 客制化键盘",
        "productInfo": "支持全键键帽图案定制",
        "image": "https://img/k80.png",
        "cateId": 12,
        "price": 699.00,
        "stock": 20,
        "isShow": 1,
        "isDel": 0,
        "isPostage": 1,
        "postage": 0,
        "activeFlashSale": False,
        "hasCustomizableSku": 1,
        "skus": [
            {
                "skuId": 3001,
                "sku": "电泳白 / 定制键帽版",
                "price": 799.00,
                "stock": 5,
                "isDefault": 1,
                "isCustomizable": 1,
            },
            {
                "skuId": 3002,
                "sku": "阳极黑 / 普通现货版",
                "price": 699.00,
                "stock": 8,
                "isDefault": 0,
                "isCustomizable": 0,
            },
        ],
    }
    addresses = [
        {
            "id": "1653369465118961669",
            "realName": "张三",
            "phone": "13800001111",
            "fullAddress": "上海市浦东新区张江路1号",
            "isDefault": 1,
        }
    ]

    fake_mall = SimpleNamespace(
        list_customizable_products=AsyncMock(
            return_value=[{"id": 201, "productName": "KlackCraft K80 客制化键盘", "hasCustomizableSku": 1}]
        ),
        get_product_detail=AsyncMock(return_value=product_detail),
        list_user_addresses=AsyncMock(return_value=addresses),
    )

    cfg = {"configurable": {"user_id": 1001}}
    with patch("app.agents.shopping_tools.get_mall_client", return_value=fake_mall):
        custom_list = await list_customizable_products.ainvoke({"keyword": "K80", "limit": 6})
        assert custom_list["ok"] is True
        assert custom_list["products"][0]["has_customizable_sku"] == 1

        detail = await get_product_detail_and_skus.ainvoke({"product_id": 201})
        assert detail["ok"] is True
        assert detail["product"]["has_customizable_sku"] == 1
        assert detail["product"]["skus"][0]["is_customizable"] == 1
        assert detail["product"]["skus"][1]["is_customizable"] == 0

        # 1. prepare_custom_order_draft 拒绝普通 SKU (is_customizable=0)
        non_custom = await prepare_custom_order_draft.ainvoke(
            {"product_id": 201, "sku_id": 3002, "quantity": 1},
            config=cfg,
        )
        assert non_custom["ok"] is False
        assert non_custom["reason"] == "sku_not_customizable"
        assert len(non_custom["customizable_skus"]) == 1
        assert non_custom["customizable_skus"][0]["sku_id"] == 3001

        # 2. prepare_order_draft 选中可定制 SKU (is_customizable=1) 自动标记 is_customizable=True 触发下单卡片上传；普通 SKU 不标记
        custom_via_regular = await prepare_order_draft.ainvoke(
            {"product_id": 201, "sku_id": 3001, "quantity": 1},
            config=cfg,
        )
        assert custom_via_regular["ok"] is True
        assert custom_via_regular["draft"]["is_customizable"] is True
        assert custom_via_regular["draft"]["custom_image_url"] is None

        normal_via_regular = await prepare_order_draft.ainvoke(
            {"product_id": 201, "sku_id": 3002, "quantity": 1},
            config=cfg,
        )
        assert normal_via_regular["ok"] is True
        assert normal_via_regular["draft"].get("is_customizable") is not True

        # 3. prepare_custom_order_draft 成功生成定制草稿
        custom_draft_res = await prepare_custom_order_draft.ainvoke(
            {
                "product_id": 201,
                "sku_id": 3001,
                "quantity": 1,
                "custom_remark": "  空格键印小龙图案  ",
            },
            config=cfg,
        )
        assert custom_draft_res["ok"] is True
        draft = custom_draft_res["draft"]
        assert draft["is_customizable"] is True
        assert draft["custom_image_url"] is None
        assert draft["custom_remark"] == "空格键印小龙图案"
        assert draft["address_id"] == "1653369465118961669"

        # 4. 秒杀商品拦截
        fake_mall.get_product_detail = AsyncMock(return_value={**product_detail, "activeFlashSale": True})
        flash_res = await prepare_custom_order_draft.ainvoke(
            {"product_id": 201, "sku_id": 3001, "quantity": 1},
            config=cfg,
        )
        assert flash_res["ok"] is False
        assert flash_res["reason"] == "active_flash_sale"

        # 5. 无地址返回 no_address
        fake_mall.get_product_detail = AsyncMock(return_value=product_detail)
        fake_mall.list_user_addresses = AsyncMock(return_value=[])
        no_addr = await prepare_custom_order_draft.ainvoke(
            {"product_id": 201, "sku_id": 3001, "quantity": 1},
            config=cfg,
        )
        assert no_addr["ok"] is False
        assert no_addr["reason"] == "no_address"


def test_route_node_image_context_and_custom_keycap_routing():
    """Review Focus #4: 验证纯发图直接路由 custom_keycap_order、带图注入上下文及上一轮定制流保护。"""
    # 1. 纯图片无文字，不调用 fallback，直接路由到 custom_keycap_order
    with patch.object(
        global_router,
        "route",
        return_value=RouteResult(intent="fallback", reason="无文字信息"),
    ):
        cmd_img_only = route_node(
            {
                "messages": [
                    HumanMessage(content="", additional_kwargs={"image_urls": ["/oss/a.png"]})
                ],
                "active_workflow": "",
            }
        )
    assert cmd_img_only.goto == "custom_keycap_order"
    assert cmd_img_only.update["active_workflow"] == "custom_keycap_order"

    # 2. 图文并茂时，router.route 收到的 context 必须包含 [用户本轮上传了 1 张定制图案图片]
    captured_contexts: list[str] = []

    def fake_route(query: str, context: str) -> RouteResult:
        captured_contexts.append(context)
        return RouteResult(intent="fallback", reason="测试降级保护")

    with patch.object(global_router, "route", side_effect=fake_route):
        cmd_with_text = route_node(
            {
                "messages": [
                    HumanMessage(
                        content="帮我印在白色 K80 上",
                        additional_kwargs={"image_urls": ["/oss/a.png"]},
                    )
                ],
                "active_workflow": "",
            }
        )
    assert len(captured_contexts) == 1
    assert "[用户本轮上传了 1 张定制图案图片]" in captured_contexts[0]
    assert cmd_with_text.goto == "custom_keycap_order"
    assert cmd_with_text.update["active_workflow"] == "custom_keycap_order"

    # 3. 带图但明确表达售后退款诉求时，保留 after_sales 路由
    captured_contexts.clear()
    with patch.object(
        global_router,
        "route",
        side_effect=lambda _q, ctx: (
            captured_contexts.append(ctx) or RouteResult(intent="after_sales", reason="明确退款")
        ),
    ):
        cmd_refund_img = route_node(
            {
                "messages": [
                    HumanMessage(
                        content="收到键盘破损了，我要申请退货退款",
                        additional_kwargs={"image_urls": ["/oss/broken.png"]},
                    )
                ],
                "active_workflow": "",
            }
        )
    assert "[用户本轮上传了 1 张定制图案图片]" in captured_contexts[0]
    assert cmd_refund_img.goto == "after_sales"

    # 3b. 带图且 LLM 识别为 after_sales / human_handoff（即使不含特定关键词）也必须保留原意图
    with patch.object(
        global_router,
        "route",
        return_value=RouteResult(intent="after_sales", reason="商品故障咨询"),
    ):
        cmd_defect_img = route_node(
            {
                "messages": [
                    HumanMessage(
                        content="按键没反应怎么处理",
                        additional_kwargs={"image_urls": ["/oss/defect.png"]},
                    )
                ],
                "active_workflow": "",
            }
        )
    assert cmd_defect_img.goto == "after_sales"
    assert cmd_defect_img.update["active_workflow"] == "after_sales"

    with patch.object(
        global_router,
        "route",
        return_value=RouteResult(intent="human_handoff", reason="用户要求真人沟通"),
    ):
        cmd_handoff_img = route_node(
            {
                "messages": [
                    HumanMessage(
                        content="帮我找真人沟通一下",
                        additional_kwargs={"image_urls": ["/oss/issue.png"]},
                    )
                ],
                "active_workflow": "",
            }
        )
    assert cmd_handoff_img.goto == "human_handoff"
    assert cmd_handoff_img.update["active_workflow"] == "human_handoff"

    # 4. 寒暄文本 + 附带图片，不得被寒暄快路径吞掉图片，应进入 custom_keycap_order
    cmd_hi_img = route_node(
        {
            "messages": [
                HumanMessage(
                    content="你好",
                    additional_kwargs={"image_urls": ["/oss/a.png"]},
                )
            ],
            "active_workflow": "",
        }
    )
    assert cmd_hi_img.goto == "custom_keycap_order"

    # 5. 上一轮为 custom_keycap_order 时，短回复避免被误判为 fallback
    with patch.object(
        global_router,
        "route",
        return_value=RouteResult(intent="fallback", reason="短句信息不足"),
    ):
        cmd_continue = route_node(
            {
                "messages": [HumanMessage(content="就选电泳白那款")],
                "active_workflow": "custom_keycap_order",
            }
        )
    assert cmd_continue.goto == "custom_keycap_order"
    assert cmd_continue.update["previous_workflow"] == "custom_keycap_order"


@pytest.mark.asyncio
async def test_custom_keycap_order_subgraph_autobind_resume_and_invalid_url_guard(tmp_path):
    """Review Focus #5: 验证自动注入最新上传图、confirm 覆盖图与备注、以及空/非法 URL 严禁调用建单。"""
    db_file = tmp_path / "custom_order_e2e.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    async def override_get_session():
        async with session_factory() as session:
            yield session

    draft_template = {
        "draft_id": "draft-custom-001",
        "product_id": 201,
        "product_name": "KlackCraft K80 客制化键盘",
        "product_image": "https://img/k80.png",
        "sku_id": 3001,
        "sku_name": "电泳白 / 定制键帽版",
        "unit_price": "799.00",
        "quantity": 1,
        "freight_price": "0.00",
        "total_pay_price": "799.00",
        "address_id": 501,
        "receiver_name": "张三",
        "receiver_phone": "13800001111",
        "receiver_address": "上海市浦东新区张江路1号",
        "available_addresses": [
            {
                "id": 501,
                "real_name": "张三",
                "phone": "13800001111",
                "full_address": "上海市浦东新区张江路1号",
                "is_default": 1,
            }
        ],
        "is_customizable": True,
        "custom_image_url": None,
        "custom_remark": "默认备注",
    }

    async def _fake_custom_agent(state, config=None):
        _ = config
        prior = list(state.get("messages") or [])
        return {
            "messages": prior
            + [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "prepare_custom_order_draft",
                            "args": {"product_id": 201, "sku_id": 3001},
                            "id": "tc-custom-1",
                            "type": "tool_call",
                        }
                    ],
                ),
                ToolMessage(
                    name="prepare_custom_order_draft",
                    tool_call_id="tc-custom-1",
                    content=json.dumps({"ok": True, "draft": draft_template}, ensure_ascii=False),
                ),
                AIMessage(content="已为您生成客制化下单草稿，请在下方确认卡片中核对定制图案并确认创建订单。"),
            ]
        }

    fake_mall = SimpleNamespace(
        direct_create_order=AsyncMock(
            return_value={
                "orderNo": "KC202612040088",
                "totalPrice": 799.00,
                "freightPrice": 0.00,
                "payPrice": 799.00,
                "remainingSeconds": 1800,
                "paymentUrl": "/order_payment?orderNo=KC202612040088",
                "paid": 0,
                "status": 0,
            }
        ),
        list_user_addresses=AsyncMock(return_value=[]),
    )

    checkpointer = MemorySaver()
    with (
        patch(
            "app.agents.custom_keycap_order.create_agent",
            return_value=SimpleNamespace(ainvoke=_fake_custom_agent),
        ),
        patch("app.agents.custom_keycap_order.get_mall_client", return_value=fake_mall),
        patch(
            "app.agents.intent_router.IntentRouter.route_model",
            new=SimpleNamespace(
                invoke=lambda _msgs: RouteResult(intent="custom_keycap_order", reason="定制下单")
            ),
        ),
    ):
        agent = await init_customer_agent(checkpointer)
        _MISSING = object()
        prev_agent = getattr(fastapi_app.state, "agent", _MISSING)
        fastapi_app.state.agent = agent
        fastapi_app.dependency_overrides[get_session] = override_get_session

        headers = {"X-Internal-Secret": settings.app.internal_secret, "X-User-Id": "1001"}
        try:
            transport = httpx.ASGITransport(app=fastapi_app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                s_resp = await client.post("/internal/cs/client/sessions", headers=headers, json={})
                sid = s_resp.json()["id"]

                # 1. 发送带图定制消息（最多 1 张；超过 1 张返回 422）-> 自动注入 interrupt draft["custom_image_url"]
                too_many_resp = await client.post(
                    f"/internal/cs/client/sessions/{sid}/chat/stream",
                    headers=headers,
                    json={
                        "message": "帮我定制白色 K80",
                        "image_urls": ["/oss/custom_keycap/first.png", "/oss/custom_keycap/latest.png"],
                    },
                )
                assert too_many_resp.status_code == 422

                chat_resp = await client.post(
                    f"/internal/cs/client/sessions/{sid}/chat/stream",
                    headers=headers,
                    json={
                        "message": "帮我定制白色 K80",
                        "image_urls": ["/oss/custom_keycap/latest.png"],
                    },
                )
                assert chat_resp.status_code == 200
                frames = _parse_sse_json_frames(chat_resp.text)
                intr_events = [d for ev, d in frames if ev == "interrupt"]
                assert len(intr_events) == 1
                assert intr_events[0]["interrupt_type"] == "order_confirm"
                assert intr_events[0]["payload"]["is_customizable"] is True
                assert intr_events[0]["payload"]["custom_image_url"] == "/oss/custom_keycap/latest.png"

                # 2. 卡片确认时替换图片与备注 -> 调用 direct_create_order 并输出 order_created 卡片
                resume_resp = await client.post(
                    f"/internal/cs/client/sessions/{sid}/resume/stream",
                    headers=headers,
                    json={
                        "action": "confirm",
                        "address_id": 501,
                        "custom_image_url": "/oss/custom_keycap/card-override.png",
                        "custom_remark": "ESC 单独印 Logo",
                    },
                )
                assert resume_resp.status_code == 200
                res_frames = _parse_sse_json_frames(resume_resp.text)
                created_cards = [d for ev, d in res_frames if ev == "card"]
                assert len(created_cards) == 1
                assert created_cards[0]["card_type"] == "order_created"
                assert created_cards[0]["payload"]["order_no"] == "KC202612040088"
                assert created_cards[0]["payload"]["is_customizable"] is True
                assert created_cards[0]["payload"]["custom_image_url"] == "/oss/custom_keycap/card-override.png"
                assert created_cards[0]["payload"]["custom_remark"] == "ESC 单独印 Logo"

                fake_mall.direct_create_order.assert_awaited_once_with(
                    user_id=1001,
                    product_id=201,
                    sku_id=3001,
                    quantity=1,
                    address_id=501,
                    idempotency_key="draft-custom-001",
                    custom_image_url="/oss/custom_keycap/card-override.png",
                    custom_remark="ESC 单独印 Logo",
                )
        finally:
            fastapi_app.dependency_overrides.clear()
            if prev_agent is _MISSING:
                if hasattr(fastapi_app.state, "agent"):
                    delattr(fastapi_app.state, "agent")
            else:
                fastapi_app.state.agent = prev_agent
            await engine.dispose()

    # 3. Review Focus #5: 直接恢复子图传入空串、None 或 javascript:alert(1) 必须被拦截，绝不调 direct_create_order
    # 即使草稿曾自动绑定过 /oss/a.png，若恢复时显式传入空串或非法协议也绝不允许回退绕过
    for idx, (initial_images, bad_image_url) in enumerate(
        [
            ([], None),
            ([], ""),
            (["/oss/a.png"], ""),
            (["/oss/a.png"], "   "),
            (["/oss/a.png"], "javascript:alert(1)"),
        ]
    ):
        fake_mall.direct_create_order.reset_mock()
        sub_checkpointer = MemorySaver()
        with (
            patch(
                "app.agents.custom_keycap_order.create_agent",
                return_value=SimpleNamespace(ainvoke=_fake_custom_agent),
            ),
            patch("app.agents.custom_keycap_order.get_mall_client", return_value=fake_mall),
            patch(
                "app.agents.intent_router.IntentRouter.route_model",
                new=SimpleNamespace(
                    invoke=lambda _msgs: RouteResult(intent="custom_keycap_order", reason="定制下单")
                ),
            ),
        ):
            graph = await init_customer_agent(sub_checkpointer)
            cfg = {"configurable": {"thread_id": f"guard-{idx}", "user_id": 1001}}
            await graph.ainvoke(
                {
                    "messages": [HumanMessage(content="定制 K80")],
                    "uploaded_custom_images": list(initial_images),
                    "user_id": 1001,
                },
                cfg,
            )
            resume_payload: dict[str, object] = {"action": "confirm", "address_id": 501}
            if bad_image_url is not None:
                resume_payload["custom_image_url"] = bad_image_url
            resumed = await graph.ainvoke(Command(resume=resume_payload), cfg)

        fake_mall.direct_create_order.assert_not_awaited()
        last_msg = resumed["messages"][-1]
        assert isinstance(last_msg, AIMessage)
        assert "上传" in last_msg.content
        assert resumed.get("turn_cards") == []
        assert resumed.get("pending_order_draft") is None

    # 4. 取消草稿：不调 direct_create_order 并清理状态
    fake_mall.direct_create_order.reset_mock()
    cancel_checkpointer = MemorySaver()
    with (
        patch(
            "app.agents.custom_keycap_order.create_agent",
            return_value=SimpleNamespace(ainvoke=_fake_custom_agent),
        ),
        patch("app.agents.custom_keycap_order.get_mall_client", return_value=fake_mall),
        patch(
            "app.agents.intent_router.IntentRouter.route_model",
            new=SimpleNamespace(
                invoke=lambda _msgs: RouteResult(intent="custom_keycap_order", reason="定制下单")
            ),
        ),
    ):
        graph = await init_customer_agent(cancel_checkpointer)
        cfg = {"configurable": {"thread_id": "cancel-custom-1", "user_id": 1001}}
        await graph.ainvoke({"messages": [HumanMessage(content="定制 K80")], "user_id": 1001}, cfg)
        canceled = await graph.ainvoke(Command(resume={"action": "cancel"}), cfg)
    fake_mall.direct_create_order.assert_not_awaited()
    assert canceled.get("pending_order_draft") is None
    assert "取消" in canceled["messages"][-1].content

    # 5. 清空预填的 custom_remark：显式传入 custom_remark="" 时必须清空草稿默认备注，传 None 给 direct_create_order
    fake_mall.direct_create_order.reset_mock()
    clear_checkpointer = MemorySaver()
    with (
        patch(
            "app.agents.custom_keycap_order.create_agent",
            return_value=SimpleNamespace(ainvoke=_fake_custom_agent),
        ),
        patch("app.agents.custom_keycap_order.get_mall_client", return_value=fake_mall),
        patch(
            "app.agents.intent_router.IntentRouter.route_model",
            new=SimpleNamespace(
                invoke=lambda _msgs: RouteResult(intent="custom_keycap_order", reason="定制下单")
            ),
        ),
    ):
        graph = await init_customer_agent(clear_checkpointer)
        cfg = {"configurable": {"thread_id": "clear-remark-1", "user_id": 1001}}
        await graph.ainvoke(
            {
                "messages": [HumanMessage(content="定制 K80")],
                "uploaded_custom_images": ["/oss/custom_keycap/latest.png"],
                "user_id": 1001,
            },
            cfg,
        )
        cleared_res = await graph.ainvoke(
            Command(
                resume={
                    "action": "confirm",
                    "address_id": 501,
                    "custom_image_url": "/oss/custom_keycap/latest.png",
                    "custom_remark": "",
                }
            ),
            cfg,
        )
    fake_mall.direct_create_order.assert_awaited_once_with(
        user_id=1001,
        product_id=201,
        sku_id=3001,
        quantity=1,
        address_id=501,
        idempotency_key="draft-custom-001",
        custom_image_url="/oss/custom_keycap/latest.png",
        custom_remark=None,
    )
    assert cleared_res["turn_cards"][0]["payload"]["custom_remark"] == ""


@pytest.mark.asyncio
async def test_custom_keycap_order_guest_mode_isolation():
    """验证访客模式下允许咨询可定制商品并展示商品卡，尝试定制下单时返回 login_required 卡片且绝不触发下单草稿中断。"""
    sample_products = [
        {
            "id": 201,
            "product_name": "KlackCraft K80 客制化键盘",
            "image": "https://img/k80.png",
            "price": "799.00",
            "stock": 5,
            "sales": 30,
            "has_customizable_sku": 1,
        }
    ]

    async def fake_guest_browse(state, config=None):
        _ = config
        return {
            "messages": list(state["messages"])
            + [
                AIMessage(
                    content="",
                    tool_calls=[{"name": "list_customizable_products", "args": {}, "id": "tc-g1", "type": "tool_call"}],
                ),
                ToolMessage(
                    name="list_customizable_products",
                    tool_call_id="tc-g1",
                    content=json.dumps({"ok": True, "products": sample_products, "count": 1}, ensure_ascii=False),
                ),
                AIMessage(content="目前 **KlackCraft K80 客制化键盘** 支持键帽图案定制。"),
            ]
        }

    async def fake_guest_order_attempt(state, config=None):
        _ = config
        return {
            "messages": list(state["messages"])
            + [
                AIMessage(content="当前为访客模式，请先登录商城账号后再上传图案并创建定制订单。"),
            ]
        }

    fake_mall = SimpleNamespace(direct_create_order=AsyncMock())

    # 1. 咨询哪些键盘支持定制 -> 正常返回 product_list 卡片，不弹 login_required
    with (
        patch(
            "app.agents.custom_keycap_order.create_agent",
            return_value=SimpleNamespace(ainvoke=fake_guest_browse),
        ),
        patch("app.agents.custom_keycap_order.get_mall_client", return_value=fake_mall),
    ):
        guest_subgraph = await init_custom_keycap_order_agent(guest_mode=True)
        browse_res = await guest_subgraph.ainvoke(
            {
                "messages": [HumanMessage(content="哪些键盘支持键帽图案定制？")],
                "is_guest": True,
                "turn_cards": [],
            }
        )
    assert browse_res.get("pending_order_draft") is None
    assert len(browse_res["turn_cards"]) == 1
    assert browse_res["turn_cards"][0]["card_type"] == "product_list"
    assert browse_res["turn_cards"][0]["payload"]["products"][0]["has_customizable_sku"] == 1

    # 2. 访客尝试定制下单 -> 返回 login_required 卡片且不触发 direct_create_order
    with (
        patch(
            "app.agents.custom_keycap_order.create_agent",
            return_value=SimpleNamespace(ainvoke=fake_guest_order_attempt),
        ),
        patch("app.agents.custom_keycap_order.get_mall_client", return_value=fake_mall),
    ):
        guest_subgraph = await init_custom_keycap_order_agent(guest_mode=True)
        order_res = await guest_subgraph.ainvoke(
            {
                "messages": [HumanMessage(content="帮我定制下单这款 K80 键盘")],
                "is_guest": True,
                "turn_cards": [],
            }
        )
    assert order_res.get("pending_order_draft") is None
    assert any(c.get("card_type") == "login_required" for c in order_res["turn_cards"])
    fake_mall.direct_create_order.assert_not_awaited()

    # 3. 访客直接向子图传入图片也必须立即返回 login_required 卡片
    with (
        patch(
            "app.agents.custom_keycap_order.create_agent",
            return_value=SimpleNamespace(ainvoke=AsyncMock(side_effect=AssertionError("不应调模型"))),
        ),
        patch("app.agents.custom_keycap_order.get_mall_client", return_value=fake_mall),
    ):
        guest_subgraph = await init_custom_keycap_order_agent(guest_mode=True)
        img_res = await guest_subgraph.ainvoke(
            {
                "messages": [
                    HumanMessage(content="按这张图定制", additional_kwargs={"image_urls": ["/oss/a.png"]})
                ],
                "is_guest": True,
                "turn_cards": [],
            }
        )
    assert img_res.get("pending_order_draft") is None
    assert any(c.get("card_type") == "login_required" for c in img_res["turn_cards"])
    fake_mall.direct_create_order.assert_not_awaited()


async def test_recommend_order_handles_customizable_sku_upload_on_confirm_card():
    """验证普通推荐下单流选中可客制化 SKU 时，下单确认卡片强制校验图片并透传定制参数。"""
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.types import Command
    from app.agents.recommend_order import init_recommend_order_agent

    draft_payload = {
        "draft_id": "draft-rec-custom-1",
        "product_id": 201,
        "product_name": "WOB rainy75 客制化三模",
        "product_image": "https://img/rainy75.png",
        "sku_id": 3001,
        "sku_name": "秘银 / 定制键帽版",
        "unit_price": "499.00",
        "quantity": 1,
        "freight_price": "0.00",
        "total_pay_price": "499.00",
        "address_id": "1653369465118961669",
        "receiver_name": "张三",
        "receiver_phone": "13800001111",
        "receiver_address": "上海市浦东新区张江路1号",
        "available_addresses": [
            {
                "id": "1653369465118961669",
                "real_name": "张三",
                "phone": "13800001111",
                "full_address": "上海市浦东新区张江路1号",
                "is_default": 1,
            }
        ],
        "is_customizable": True,
        "custom_image_url": None,
        "custom_remark": "",
    }

    async def fake_shopping_advisor(state_input: dict[str, Any], config: Any = None):
        return {
            "messages": [
                *state_input["messages"],
                ToolMessage(
                    content=json.dumps({"ok": True, "draft": draft_payload}, ensure_ascii=False),
                    name="prepare_order_draft",
                    tool_call_id="call-rec-custom-1",
                ),
                AIMessage(content="已在下方生成客制化下单确认卡片，请上传定制图案后确认创建待支付订单。"),
            ]
        }

    fake_mall = SimpleNamespace(
        direct_create_order=AsyncMock(
            return_value={
                "orderNo": "ORD20261208001",
                "payPrice": "499.00",
                "remainingSeconds": 1800,
                "paymentUrl": "/order_payment?orderNo=ORD20261208001",
                "paid": 0,
                "status": 0,
            }
        ),
        list_user_addresses=AsyncMock(return_value=[]),
    )

    with (
        patch(
            "app.agents.recommend_order.create_agent",
            return_value=SimpleNamespace(ainvoke=fake_shopping_advisor),
        ),
        patch("app.agents.recommend_order.get_mall_client", return_value=fake_mall),
    ):
        from langgraph.graph import END, START, StateGraph
        from app.agents.schemas import CustomerAgentState

        rec_subgraph = await init_recommend_order_agent(guest_mode=False)
        wrapper = StateGraph(CustomerAgentState)
        wrapper.add_node("recommend_order", rec_subgraph)
        wrapper.add_edge(START, "recommend_order")
        wrapper.add_edge("recommend_order", END)
        graph = wrapper.compile(checkpointer=MemorySaver())

        # 1. 未传图时点击确认 -> 拦截，不调用 direct_create_order
        cfg1 = {"configurable": {"thread_id": "rec-custom-missing", "user_id": 1001}}
        first = await graph.ainvoke(
            {"messages": [HumanMessage(content="帮我买这把 rainy75")], "user_id": 1001, "turn_cards": []},
            config=cfg1,
        )
        assert "__interrupt__" in first
        missing_res = await graph.ainvoke(
            Command(resume={"action": "confirm", "address_id": "1653369465118961669"}),
            config=cfg1,
        )
        assert "定制图案图片缺失或链接格式不合法" in str(missing_res["messages"][-1].content)
        fake_mall.direct_create_order.assert_not_awaited()

        # 2. 卡片中上传有效图案并填备注后确认 -> 正常建单并透传定制字段
        cfg2 = {"configurable": {"thread_id": "rec-custom-ok", "user_id": 1001}}
        second = await graph.ainvoke(
            {"messages": [HumanMessage(content="帮我买这把 rainy75")], "user_id": 1001, "turn_cards": []},
            config=cfg2,
        )
        assert "__interrupt__" in second
        ok_res = await graph.ainvoke(
            Command(
                resume={
                    "action": "confirm",
                    "address_id": "1653369465118961669",
                    "custom_image_url": "https://cdn.klackshop.com/custom/rainy75.png",
                    "custom_remark": "ESC 键印猫爪",
                }
            ),
            config=cfg2,
        )
        fake_mall.direct_create_order.assert_awaited_once_with(
            user_id=1001,
            product_id=201,
            sku_id=3001,
            quantity=1,
            address_id=1653369465118961669,
            idempotency_key="draft-rec-custom-1",
            custom_image_url="https://cdn.klackshop.com/custom/rainy75.png",
            custom_remark="ESC 键印猫爪",
        )
        assert ok_res["turn_cards"][0]["card_type"] == "order_created"
        assert ok_res["turn_cards"][0]["payload"]["is_customizable"] is True
        assert ok_res["turn_cards"][0]["payload"]["custom_image_url"] == "https://cdn.klackshop.com/custom/rainy75.png"
        assert ok_res["turn_cards"][0]["payload"]["custom_remark"] == "ESC 键印猫爪"


async def test_recommend_order_customizable_sku_rejects_bad_url_and_clears_remark():
    """验证推荐流可客制化 SKU 拦截非法 URL（javascript: / /\\）且支持显式清空预填备注。"""
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import Command
    from app.agents.recommend_order import init_recommend_order_agent
    from app.agents.schemas import CustomerAgentState

    draft_payload = {
        "draft_id": "draft-rec-custom-2",
        "product_id": 201,
        "product_name": "WOB rainy75 客制化三模",
        "product_image": "https://img/rainy75.png",
        "sku_id": 3001,
        "sku_name": "秘银 / 定制键帽版",
        "unit_price": "499.00",
        "quantity": 1,
        "freight_price": "0.00",
        "total_pay_price": "499.00",
        "address_id": "1653369465118961669",
        "receiver_name": "张三",
        "receiver_phone": "13800001111",
        "receiver_address": "上海市浦东新区张江路1号",
        "available_addresses": [
            {
                "id": "1653369465118961669",
                "real_name": "张三",
                "phone": "13800001111",
                "full_address": "上海市浦东新区张江路1号",
                "is_default": 1,
            }
        ],
        "is_customizable": True,
        "custom_image_url": "/oss/custom_keycap/prebound.png",
        "custom_remark": "旧预填备注",
    }

    async def fake_shopping_advisor(state_input: dict[str, Any], config: Any = None):
        return {
            "messages": [
                *state_input["messages"],
                ToolMessage(
                    content=json.dumps({"ok": True, "draft": draft_payload}, ensure_ascii=False),
                    name="prepare_order_draft",
                    tool_call_id="call-rec-custom-2",
                ),
                AIMessage(content="请在下方卡片确认定制信息。"),
            ]
        }

    fake_mall = SimpleNamespace(
        direct_create_order=AsyncMock(
            return_value={
                "orderNo": "ORD20261208002",
                "payPrice": "499.00",
                "remainingSeconds": 1800,
                "paymentUrl": "/order_payment?orderNo=ORD20261208002",
                "paid": 0,
                "status": 0,
            }
        ),
        list_user_addresses=AsyncMock(return_value=[]),
    )

    with (
        patch(
            "app.agents.recommend_order.create_agent",
            return_value=SimpleNamespace(ainvoke=fake_shopping_advisor),
        ),
        patch("app.agents.recommend_order.get_mall_client", return_value=fake_mall),
    ):
        rec_subgraph = await init_recommend_order_agent(guest_mode=False)
        wrapper = StateGraph(CustomerAgentState)
        wrapper.add_node("recommend_order", rec_subgraph)
        wrapper.add_edge(START, "recommend_order")
        wrapper.add_edge("recommend_order", END)
        graph = wrapper.compile(checkpointer=MemorySaver())

        # 1. 非法协议 / 协议相对路径被拦截，不调用 direct_create_order
        for idx, bad_url in enumerate(("javascript:alert(1)", "/\\evil.com/x.png")):
            cfg_bad = {"configurable": {"thread_id": f"rec-custom-bad-{idx}", "user_id": 1001}}
            await graph.ainvoke(
                {"messages": [HumanMessage(content="买这把")], "user_id": 1001, "turn_cards": []},
                config=cfg_bad,
            )
            bad_res = await graph.ainvoke(
                Command(
                    resume={
                        "action": "confirm",
                        "address_id": "1653369465118961669",
                        "custom_image_url": bad_url,
                    }
                ),
                config=cfg_bad,
            )
            assert "定制图案图片缺失或链接格式不合法" in str(bad_res["messages"][-1].content)
        fake_mall.direct_create_order.assert_not_awaited()

        # 2. 显式传入 custom_remark="" 清空预填备注（不回退到 "旧预填备注"）
        cfg_clear = {"configurable": {"thread_id": "rec-custom-clear-remark", "user_id": 1001}}
        await graph.ainvoke(
            {"messages": [HumanMessage(content="买这把")], "user_id": 1001, "turn_cards": []},
            config=cfg_clear,
        )
        clear_res = await graph.ainvoke(
            Command(
                resume={
                    "action": "confirm",
                    "address_id": "1653369465118961669",
                    "custom_image_url": "/oss/custom_keycap/new.png",
                    "custom_remark": "",
                }
            ),
            config=cfg_clear,
        )
        fake_mall.direct_create_order.assert_awaited_once_with(
            user_id=1001,
            product_id=201,
            sku_id=3001,
            quantity=1,
            address_id=1653369465118961669,
            idempotency_key="draft-rec-custom-2",
            custom_image_url="/oss/custom_keycap/new.png",
            custom_remark=None,
        )
        assert clear_res["turn_cards"][0]["payload"]["custom_remark"] == ""


async def test_recommend_order_non_customizable_sku_does_not_require_or_send_custom_image():
    """验证普通非客制化 SKU 走推荐下单流时不需要上传图案，也不向后端传递定制参数。"""
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import Command
    from app.agents.recommend_order import init_recommend_order_agent
    from app.agents.schemas import CustomerAgentState

    regular_draft = {
        "draft_id": "draft-rec-regular-1",
        "product_id": 202,
        "product_name": "ikbc C108 有线 108 键",
        "product_image": "https://img/c108.png",
        "sku_id": 3002,
        "sku_name": "经典黑 / Cherry红轴",
        "unit_price": "221.94",
        "quantity": 1,
        "freight_price": "0.00",
        "total_pay_price": "221.94",
        "address_id": "1653369465118961669",
        "receiver_name": "张三",
        "receiver_phone": "13800001111",
        "receiver_address": "上海市浦东新区张江路1号",
        "available_addresses": [
            {
                "id": "1653369465118961669",
                "real_name": "张三",
                "phone": "13800001111",
                "full_address": "上海市浦东新区张江路1号",
                "is_default": 1,
            }
        ],
    }

    async def fake_regular_advisor(state_input: dict[str, Any], config: Any = None):
        return {
            "messages": [
                *state_input["messages"],
                ToolMessage(
                    content=json.dumps({"ok": True, "draft": regular_draft}, ensure_ascii=False),
                    name="prepare_order_draft",
                    tool_call_id="call-rec-regular-1",
                ),
                AIMessage(content="已生成普通订单确认卡片。"),
            ]
        }

    fake_mall = SimpleNamespace(
        direct_create_order=AsyncMock(
            return_value={
                "orderNo": "ORD20261208003",
                "payPrice": "221.94",
                "remainingSeconds": 1800,
                "paymentUrl": "/order_payment?orderNo=ORD20261208003",
                "paid": 0,
                "status": 0,
            }
        ),
        list_user_addresses=AsyncMock(return_value=[]),
    )

    with (
        patch(
            "app.agents.recommend_order.create_agent",
            return_value=SimpleNamespace(ainvoke=fake_regular_advisor),
        ),
        patch("app.agents.recommend_order.get_mall_client", return_value=fake_mall),
    ):
        rec_subgraph = await init_recommend_order_agent(guest_mode=False)
        wrapper = StateGraph(CustomerAgentState)
        wrapper.add_node("recommend_order", rec_subgraph)
        wrapper.add_edge(START, "recommend_order")
        wrapper.add_edge("recommend_order", END)
        graph = wrapper.compile(checkpointer=MemorySaver())

        cfg = {"configurable": {"thread_id": "rec-regular-ok", "user_id": 1001}}
        await graph.ainvoke(
            {"messages": [HumanMessage(content="买这把 C108")], "user_id": 1001, "turn_cards": []},
            config=cfg,
        )
        res = await graph.ainvoke(
            Command(resume={"action": "confirm", "address_id": "1653369465118961669"}),
            config=cfg,
        )
        fake_mall.direct_create_order.assert_awaited_once_with(
            user_id=1001,
            product_id=202,
            sku_id=3002,
            quantity=1,
            address_id=1653369465118961669,
            idempotency_key="draft-rec-regular-1",
        )
        assert res["turn_cards"][0]["card_type"] == "order_created"
        assert "is_customizable" not in res["turn_cards"][0]["payload"]
