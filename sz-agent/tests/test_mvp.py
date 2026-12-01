import json
import re
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.modules.chat_thread.models  # noqa: F401 - 注册 ORM 表结构
from app.agents.chitchat import MAX_COUNT, ChitChatWorkflow
from app.agents.intent_router import (
    SOCIAL_RESPONSES,
    IntentRouter,
    match_social_intent,
    router as global_router,
)
from app.agents.orchestrator import init_customer_agent, route_node
from app.agents.schemas import RouteResult
from app.common.models import Base
from app.infra.database import get_session
from app.main import app as fastapi_app


def test_social_greeting_fast_path_skips_llm():
    """验证寒暄正则表达式可直接秒回，不触发大模型调用。"""
    assert match_social_intent("你好！") == "greeting"
    assert match_social_intent("多谢您") == "thanks"
    assert match_social_intent("拜拜~") == "goodbye"
    assert match_social_intent("帮我推荐一款键盘") is None

    local_router = IntentRouter()
    with patch.object(IntentRouter, "route_model", side_effect=AssertionError("不应调用大模型")):
        reply = local_router.route("你好呀！", "")
    assert reply == SOCIAL_RESPONSES["greeting"]


def test_route_node_routes_to_branches_and_greeting_end():
    """验证 route_node 对寒暄快路径直接 END，对其他意图正确跳转对应分支。"""
    cmd_greeting = route_node({"messages": [HumanMessage(content="在吗？")]})
    assert cmd_greeting.goto == "__end__"
    assert cmd_greeting.update["active_workflow"] == "chitchat"
    assert cmd_greeting.update["messages"][0].content == SOCIAL_RESPONSES["greeting"]

    with patch.object(
        global_router,
        "route",
        return_value=RouteResult(intent="recommend_order", reason="用户想选购键盘"),
    ):
        cmd_shop = route_node(
            {
                "messages": [HumanMessage(content="推荐一款打游戏用的机械键盘")],
                "active_workflow": "chitchat",
            }
        )
    assert cmd_shop.goto == "recommend_order"
    assert cmd_shop.update["active_workflow"] == "recommend_order"
    assert cmd_shop.update["previous_workflow"] == "chitchat"


def test_chitchat_workflow_max_count_cap_and_reset():
    """验证闲聊子图连续达到 MAX_COUNT=2 次后自动拉回业务，切换分支后计数清零。"""
    workflow = ChitChatWorkflow()
    fake_llm = GenericFakeChatModel(
        messages=iter([AIMessage(content="今天天气确实不错！需要看看键盘吗？"), AIMessage(content="哈哈是的～"), AIMessage(content="聊完啦，看看外设？")])
    )
    workflow._model = fake_llm

    state_first = {
        "messages": [HumanMessage(content="今天天气真好")],
        "previous_workflow": "chitchat",
        "active_workflow": "chitchat",
        "chitchat_count": 0,
    }
    res1 = workflow.chitchat(state_first)
    assert res1["chitchat_count"] == 1

    state_second = {
        "messages": [HumanMessage(content="再聊聊")],
        "previous_workflow": "chitchat",
        "active_workflow": "chitchat",
        "chitchat_count": MAX_COUNT,
    }
    res_capped = workflow.chitchat(state_second)
    assert "外设选购推荐" in res_capped["messages"][0].content
    assert "chitchat_count" not in res_capped

    # 上一轮是其他业务分支时，count 自动归零，允许重新闲聊
    state_reset = {
        "messages": [HumanMessage(content="顺便问句周末愉快")],
        "previous_workflow": "recommend_order",
        "active_workflow": "chitchat",
        "chitchat_count": MAX_COUNT,
    }
    res_reset = workflow.chitchat(state_reset)
    assert res_reset["chitchat_count"] == 1


def _parse_sse_frames(raw_text: str) -> list[tuple[str, str]]:
    """从原始 SSE 文本中解析 (event, data) 事件帧列表。"""
    frames: list[tuple[str, str]] = []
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
                parsed = json.loads(raw_data)
            except json.JSONDecodeError:
                parsed = raw_data
            frames.append((ev_name, str(parsed)))
    return frames


@pytest.mark.asyncio
async def test_mvp_http_chat_threads_and_sse_flow(tmp_path):
    """端到端测试：会话创建、重命名、跨用户隔离、SSE 对话流、历史读取与删除清理。"""
    db_file = tmp_path / "mvp_test.db"
    test_engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        test_engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    async def override_get_session():
        async with session_factory() as session:
            yield session

    checkpointer = MemorySaver()
    # 测试中直接编排不访问外网的假模型
    with (
        patch(
            "app.agents.chitchat.ChitChatWorkflow.model",
            new=GenericFakeChatModel(messages=iter([AIMessage(content="今天真是适合敲机械键盘的一天～")])),
        ),
        patch(
            "app.agents.intent_router.IntentRouter.route_model",
            new=SimpleNamespace(
                invoke=lambda _msgs: RouteResult(intent="chitchat", reason="普通日常聊天")
            ),
        ),
    ):
        agent = await init_customer_agent(checkpointer)
        fastapi_app.state.agent = agent
        fastapi_app.dependency_overrides[get_session] = override_get_session

        try:
            transport = httpx.ASGITransport(app=fastapi_app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # 1. 健康检查
                health_resp = await client.get("/health")
                assert health_resp.status_code == 200
                assert health_resp.json() == {"status": "ok"}

                # 2. 创建会话与列表、重命名
                create_resp = await client.post(
                    "/api/v1/chat-threads",
                    headers={"x-user-id": "1001"},
                    json={"title": "  键盘选购  "},
                )
                assert create_resp.status_code == 200
                thread = create_resp.json()
                thread_id = thread["id"]
                assert thread["title"] == "键盘选购"

                rename_resp = await client.patch(
                    f"/api/v1/chat-threads/{thread_id}",
                    headers={"x-user-id": "1001"},
                    json={"title": "我的咨询会话"},
                )
                assert rename_resp.status_code == 200
                assert rename_resp.json()["title"] == "我的咨询会话"

                list_resp = await client.get("/api/v1/chat-threads", headers={"x-user-id": "1001"})
                assert list_resp.status_code == 200
                assert len(list_resp.json()) == 1

                # 3. 跨用户越权访问必须返回 404
                forbidden_resp = await client.get(
                    f"/api/v1/chat-threads/{thread_id}/messages",
                    headers={"x-user-id": "2002"},
                )
                assert forbidden_resp.status_code == 404
                assert forbidden_resp.json()["code"] == "CHAT_THREAD_NOT_FOUND"

                # 4. 第1轮对话：寒暄快路径
                sse1_resp = await client.post(
                    "/api/v1/chat",
                    headers={"x-user-id": "1001"},
                    json={"thread_id": thread_id, "message": "你好"},
                )
                assert sse1_resp.status_code == 200
                assert "text/event-stream" in sse1_resp.headers["content-type"]
                frames1 = _parse_sse_frames(sse1_resp.text)
                assert frames1[-1] == ("done", "END")
                combined1 = "".join(data for ev, data in frames1 if ev == "message")
                assert "咔嗒造物" in combined1

                # 5. 第2轮对话：走 IntentRouter -> ChitChatWorkflow
                sse2_resp = await client.post(
                    "/api/v1/chat",
                    headers={"x-user-id": "1001"},
                    json={"thread_id": thread_id, "message": "今天天气不错呀"},
                )
                assert sse2_resp.status_code == 200
                frames2 = _parse_sse_frames(sse2_resp.text)
                assert frames2[-1] == ("done", "END")
                combined2 = "".join(data for ev, data in frames2 if ev == "message")
                assert "机械键盘" in combined2

                # 6. 验证 Checkpointer 自动持久化的历史消息读取
                hist_resp = await client.get(
                    f"/api/v1/chat-threads/{thread_id}/messages",
                    headers={"x-user-id": "1001"},
                )
                assert hist_resp.status_code == 200
                hist_msgs = hist_resp.json()["messages"]
                assert [m["role"] for m in hist_msgs] == [
                    "user",
                    "assistant",
                    "user",
                    "assistant",
                ]

                # 7. 删除会话后不可再访问
                del_resp = await client.delete(
                    f"/api/v1/chat-threads/{thread_id}",
                    headers={"x-user-id": "1001"},
                )
                assert del_resp.status_code == 204
                after_del = await client.get(
                    f"/api/v1/chat-threads/{thread_id}/messages",
                    headers={"x-user-id": "1001"},
                )
                assert after_del.status_code == 404
        finally:
            fastapi_app.dependency_overrides.clear()
            await test_engine.dispose()


@pytest.mark.asyncio
async def test_client_compat_routes_for_java_proxy_and_sz_pc(tmp_path):
    """验证 /internal/cs/client/** 兼容透传路由对 Java 代理与 sz-pc 前端的契约兼容性。"""
    from app.core.config import settings

    db_file = tmp_path / "mvp_compat_test.db"
    test_engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        test_engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    async def override_get_session():
        async with session_factory() as session:
            yield session

    checkpointer = MemorySaver()
    agent = await init_customer_agent(checkpointer)
    fastapi_app.state.agent = agent
    fastapi_app.dependency_overrides[get_session] = override_get_session

    secret = settings.app.internal_secret
    valid_headers = {"X-Internal-Secret": secret, "X-User-Id": "1001"}

    try:
        transport = httpx.ASGITransport(app=fastapi_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. 缺少或错误的内网密钥必须返回 401
            unauth_resp = await client.get("/internal/cs/client/sessions", headers={"X-User-Id": "1001"})
            assert unauth_resp.status_code == 401
            bad_resp = await client.get(
                "/internal/cs/client/sessions",
                headers={"X-Internal-Secret": "wrong-secret", "X-User-Id": "1001"},
            )
            assert bad_resp.status_code == 401

            # 2. 初始空会话列表返回 {"items": []}，且携带 9850 Origin 时不重复下发 CORS 头
            list_empty = await client.get(
                "/internal/cs/client/sessions?limit=20",
                headers={**valid_headers, "Origin": "http://localhost:9850"},
            )
            assert list_empty.status_code == 200
            assert list_empty.json() == {"items": []}
            assert "access-control-allow-origin" not in list_empty.headers
            assert "access-control-allow-credentials" not in list_empty.headers

            # 3. 新建会话返回完整 CsSession JSON（支持空 body）
            create_resp = await client.post("/internal/cs/client/sessions", headers=valid_headers, json={})
            assert create_resp.status_code == 200
            created = create_resp.json()
            sid = created["id"]
            assert created["user_id"] == 1001
            assert created["title"] == "新会话"
            assert created["status"] == "ACTIVE"
            assert created["has_pending_interrupt"] is False

            # 4. 发起流式对话应返回 meta -> token({"delta": ...}) -> done({"message_id": ..., "finish_reason": "stop"})
            sse_resp = await client.post(
                f"/internal/cs/client/sessions/{sid}/chat/stream",
                headers=valid_headers,
                json={"message": "你好", "force_ticket": False},
            )
            assert sse_resp.status_code == 200
            frames = _parse_sse_frames(sse_resp.text)
            assert frames[0][0] == "meta"
            meta_obj = json.loads(frames[0][1].replace("'", '"')) if frames[0][1].startswith("{") else {}
            assert meta_obj.get("session_id") == sid
            assert any(ev == "token" for ev, _ in frames)
            assert frames[-1][0] == "done"

            # 5. 查询消息历史应返回 CsSessionMessagesResponse 且首句自动更新标题
            hist_resp = await client.get(
                f"/internal/cs/client/sessions/{sid}/messages",
                headers=valid_headers,
            )
            assert hist_resp.status_code == 200
            hist_data = hist_resp.json()
            assert hist_data["session"]["title"] == "你好"
            assert hist_data["pending_interrupt"] is None
            assert [m["role"] for m in hist_data["messages"]] == ["user", "assistant"]

            # 6. 跨用户流式请求应在开流前直接返回 404 JSON
            cross_user_resp = await client.post(
                f"/internal/cs/client/sessions/{sid}/chat/stream",
                headers={"X-Internal-Secret": secret, "X-User-Id": "2002"},
                json={"message": "你好"},
            )
            assert cross_user_resp.status_code == 404

            # 7. 工单占位接口返回空分页 200
            tickets_resp = await client.get(
                "/internal/cs/client/tickets?page=1&limit=30",
                headers=valid_headers,
            )
            assert tickets_resp.status_code == 200
            assert tickets_resp.json()["items"] == []

            # 8. 跨用户删除会话返回 404，本人删除返回 200 并彻底清理会话与历史
            cross_del = await client.delete(
                f"/internal/cs/client/sessions/{sid}",
                headers={"X-Internal-Secret": secret, "X-User-Id": "2002"},
            )
            assert cross_del.status_code == 404

            owner_del = await client.delete(
                f"/internal/cs/client/sessions/{sid}",
                headers=valid_headers,
            )
            assert owner_del.status_code == 200
            assert owner_del.json() == {"deleted": True, "session_id": sid}

            list_after_del = await client.get(
                "/internal/cs/client/sessions?limit=20",
                headers=valid_headers,
            )
            assert list_after_del.status_code == 200
            assert list_after_del.json() == {"items": []}

            msg_after_del = await client.get(
                f"/internal/cs/client/sessions/{sid}/messages",
                headers=valid_headers,
            )
            assert msg_after_del.status_code == 404
    finally:
        fastapi_app.dependency_overrides.clear()
        await test_engine.dispose()
