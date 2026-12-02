from __future__ import annotations

import json
import re
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.modules.chat_thread.models  # noqa: F401
import app.modules.tickets.models  # noqa: F401
import app.rag.models  # noqa: F401
from app.agents.human_handoff import TicketExtractionResult
from app.agents.orchestrator import init_customer_agent
from app.agents.schemas import RouteResult
from app.common.models import Base
from app.core.config import settings
from app.infra.database import get_session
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
async def test_force_ticket_bypasses_greeting_and_deduplicates_active_session_ticket(tmp_path):
    """force_ticket=True 必须跳过寒暄快路径直接建单并输出 ticket_created 卡片；同会话再次转人工追加回复。"""
    db_file = tmp_path / "tickets_force.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    async def override_get_session():
        async with session_factory() as session:
            yield session

    checkpointer = MemorySaver()
    with (
        patch("app.agents.human_handoff.AsyncSessionFactory", session_factory),
        patch.object(settings.llm, "api_key", ""),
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

                # 1. 即便输入「你好」，只要 force_ticket=True 仍直达 human_handoff
                first_resp = await client.post(
                    f"/internal/cs/client/sessions/{sid}/chat/stream",
                    headers=headers,
                    json={"message": "你好", "force_ticket": True},
                )
                assert first_resp.status_code == 200
                frames1 = _parse_sse_json_frames(first_resp.text)
                cards1 = [d for ev, d in frames1 if ev == "card"]
                assert len(cards1) == 1
                assert cards1[0]["card_type"] == "ticket_created"
                ticket_payload = cards1[0]["payload"]
                assert ticket_payload["ticket_no"].startswith("TK")
                assert ticket_payload["status"] == "OPEN"
                assert ticket_payload["tab"] == "tickets"
                text1 = "".join(
                    d.get("delta", "") for ev, d in frames1 if ev == "token" and isinstance(d, dict)
                )
                assert ticket_payload["ticket_no"] in text1
                assert frames1[-1][1]["finish_reason"] == "stop"

                # 2. 同一会话再次转人工：复用原工单并追加 USER 回复
                second_resp = await client.post(
                    f"/internal/cs/client/sessions/{sid}/chat/stream",
                    headers=headers,
                    json={"message": "补充订单 ORDER202612020001 请加急处理", "force_ticket": True},
                )
                assert second_resp.status_code == 200
                frames2 = _parse_sse_json_frames(second_resp.text)
                cards2 = [d for ev, d in frames2 if ev == "card"]
                assert len(cards2) == 1
                assert cards2[0]["payload"]["id"] == ticket_payload["id"]
                assert cards2[0]["payload"]["related_order_no"] == "ORDER202612020001"

                list_resp = await client.get("/internal/cs/client/tickets", headers=headers)
                assert list_resp.status_code == 200
                assert list_resp.json()["total"] == 1

                detail_resp = await client.get(
                    f"/internal/cs/client/tickets/{ticket_payload['id']}",
                    headers=headers,
                )
                assert detail_resp.status_code == 200
                replies = detail_resp.json()["replies"]
                assert len(replies) == 2
                assert [r["content"] for r in replies] == [
                    "你好",
                    "补充订单 ORDER202612020001 请加急处理",
                ]
        finally:
            fastapi_app.dependency_overrides.clear()
            await engine.dispose()


@pytest.mark.asyncio
async def test_natural_handoff_intent_extracts_order_no_and_category(tmp_path):
    """自然对话路由至 human_handoff 时，正确提取真实订单号与工单分类并防幻觉订单号。"""
    db_file = tmp_path / "tickets_natural.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    async def override_get_session():
        async with session_factory() as session:
            yield session

    fake_extractor = SimpleNamespace(
        ainvoke=lambda _msgs: _async_return(
            TicketExtractionResult(
                category="order_issue",
                title="订单延迟未发货催单投诉",
                summary="用户反馈订单 ORDER202612020001 下单后迟迟未发货，要求人工核实并催促出库。",
                related_order_no="ORDER202612020001",
            )
        )
    )

    async def _async_return(val):
        return val

    checkpointer = MemorySaver()
    with (
        patch("app.agents.human_handoff.AsyncSessionFactory", session_factory),
        patch.object(settings.llm, "api_key", "dummy-key"),
        patch("app.agents.human_handoff.HumanHandoffWorkflow.extract_model", fake_extractor),
        patch(
            "app.agents.intent_router.IntentRouter.route_model",
            new=SimpleNamespace(
                invoke=lambda _msgs: RouteResult(intent="human_handoff", reason="明确要求转人工投诉催发货")
            ),
        ),
    ):
        agent = await init_customer_agent(checkpointer)
        fastapi_app.state.agent = agent
        fastapi_app.dependency_overrides[get_session] = override_get_session
        headers = {"X-Internal-Secret": settings.app.internal_secret, "X-User-Id": "1002"}
        try:
            transport = httpx.ASGITransport(app=fastapi_app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                s_resp = await client.post("/internal/cs/client/sessions", headers=headers, json={})
                sid = s_resp.json()["id"]

                resp = await client.post(
                    f"/internal/cs/client/sessions/{sid}/chat/stream",
                    headers=headers,
                    json={"message": "订单 ORDER202612020001 三天了还不发货我要投诉转人工！"},
                )
                assert resp.status_code == 200
                frames = _parse_sse_json_frames(resp.text)
                cards = [d for ev, d in frames if ev == "card"]
                assert len(cards) == 1
                payload = cards[0]["payload"]
                assert payload["category"] == "order_issue"
                assert payload["title"] == "订单延迟未发货催单投诉"
                assert payload["related_order_no"] == "ORDER202612020001"
        finally:
            fastapi_app.dependency_overrides.clear()
            await engine.dispose()


@pytest.mark.asyncio
async def test_client_and_admin_tickets_e2e_permissions_replay_and_close(tmp_path):
    """端到端覆盖用户端与管理端工单查询、越权隔离、追问复位、管理端中文名解码、会话回放、关闭与 409 防线。"""
    db_file = tmp_path / "tickets_e2e.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    async def override_get_session():
        async with session_factory() as session:
            yield session

    checkpointer = MemorySaver()
    with (
        patch("app.agents.human_handoff.AsyncSessionFactory", session_factory),
        patch.object(settings.llm, "api_key", ""),
    ):
        agent = await init_customer_agent(checkpointer)
        fastapi_app.state.agent = agent
        fastapi_app.dependency_overrides[get_session] = override_get_session

        user1_headers = {"X-Internal-Secret": settings.app.internal_secret, "X-User-Id": "5"}
        user2_headers = {"X-Internal-Secret": settings.app.internal_secret, "X-User-Id": "6"}
        admin_headers = {
            "X-Internal-Secret": settings.app.internal_secret,
            "X-Admin-Id": "88",
            "X-Admin-Name": "%E5%94%AE%E5%90%8E%E4%B8%93%E5%91%98A",
        }
        try:
            transport = httpx.ASGITransport(app=fastapi_app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # 1. 创建会话 -> 寒暄一轮 -> 强制转人工创建两张工单
                s1 = (await client.post("/internal/cs/client/sessions", headers=user1_headers, json={})).json()["id"]
                await client.post(
                    f"/internal/cs/client/sessions/{s1}/chat/stream",
                    headers=user1_headers,
                    json={"message": "你好"},
                )
                handoff1 = await client.post(
                    f"/internal/cs/client/sessions/{s1}/chat/stream",
                    headers=user1_headers,
                    json={"message": "我的订单 ORDER202612028888 还没收到货", "force_ticket": True},
                )
                ticket1 = [d for ev, d in _parse_sse_json_frames(handoff1.text) if ev == "card"][0]["payload"]
                t1_id = ticket1["id"]

                s2 = (await client.post("/internal/cs/client/sessions", headers=user1_headers, json={})).json()["id"]
                handoff2 = await client.post(
                    f"/internal/cs/client/sessions/{s2}/chat/stream",
                    headers=user1_headers,
                    json={"message": "键盘轴体坏了一个申请售后换货", "force_ticket": True},
                )
                ticket2 = [d for ev, d in _parse_sse_json_frames(handoff2.text) if ev == "card"][0]["payload"]
                t2_id = ticket2["id"]

                # 2. 用户端越权隔离与非法 UUID 校验
                assert (await client.get(f"/internal/cs/client/tickets/{t1_id}", headers=user2_headers)).status_code == 404
                assert (await client.get("/internal/cs/client/tickets/not-a-uuid", headers=user1_headers)).status_code == 404
                assert (
                    await client.post(
                        f"/internal/cs/client/tickets/{t1_id}/replies",
                        headers=user2_headers,
                        json={"content": "越权追问"},
                    )
                ).status_code == 404

                # 3. 管理端分页检索 & 多条件筛选
                admin_list = await client.get(
                    "/internal/cs/admin/tickets?status=OPEN&related_order_no=ORDER202612028888",
                    headers=admin_headers,
                )
                assert admin_list.status_code == 200
                admin_data = admin_list.json()
                assert admin_data["total"] == 1
                assert admin_data["items"][0]["id"] == t1_id

                # 4. 管理端详情含 replies 与 Checkpointer 会话回放
                admin_detail = await client.get(
                    f"/internal/cs/admin/tickets/{t1_id}",
                    headers=admin_headers,
                )
                assert admin_detail.status_code == 200
                detail_json = admin_detail.json()
                assert len(detail_json["replies"]) == 1
                assert len(detail_json["session_messages"]) >= 3
                assert detail_json["session_messages"][0]["role"] == "user"

                # 5. 管理端回复（验证 X-Admin-Name URL 解码 + 状态切 REPLIED + 会话同步通知）
                admin_reply = await client.post(
                    f"/internal/cs/admin/tickets/{t1_id}/reply",
                    headers=admin_headers,
                    json={"content": "已帮您联系仓库加急打包，今天下午发出。", "close_ticket": False},
                )
                assert admin_reply.status_code == 200
                replied_json = admin_reply.json()
                assert replied_json["status"] == "REPLIED"
                assert replied_json["replies"][-1]["sender_type"] == "ADMIN"
                assert replied_json["replies"][-1]["sender_name"] == "售后专员A"

                session_hist = await client.get(
                    f"/internal/cs/client/sessions/{s1}/messages",
                    headers=user1_headers,
                )
                assert session_hist.status_code == 200
                assert any("【人工客服回复】" in m["content"] for m in session_hist.json()["messages"])

                # 6. 用户追问：状态从 REPLIED 切回 OPEN
                user_followup = await client.post(
                    f"/internal/cs/client/tickets/{t1_id}/replies",
                    headers=user1_headers,
                    json={"content": "好的，发出后麻烦把单号发我下"},
                )
                assert user_followup.status_code == 200
                assert user_followup.json()["status"] == "OPEN"
                assert user_followup.json()["replies"][-1]["sender_type"] == "USER"

                # 用户列表支持 status 筛选
                open_tickets = await client.get("/internal/cs/client/tickets?status=OPEN", headers=user1_headers)
                assert open_tickets.status_code == 200
                assert open_tickets.json()["total"] == 2

                # 7. 管理端回复并直接关闭工单 -> 再追问必须返回 409
                reply_close = await client.post(
                    f"/internal/cs/admin/tickets/{t1_id}/reply",
                    headers=admin_headers,
                    json={"content": "快递单号 SF123456789，已发出。", "close_ticket": True},
                )
                assert reply_close.status_code == 200
                assert reply_close.json()["status"] == "CLOSED"
                assert reply_close.json()["closed_at"] is not None

                closed_followup = await client.post(
                    f"/internal/cs/client/tickets/{t1_id}/replies",
                    headers=user1_headers,
                    json={"content": "还能再问一句吗"},
                )
                assert closed_followup.status_code == 409
                assert closed_followup.json()["code"] == "TICKET_CLOSED"

                # 8. 管理端单独关闭另一张工单（带 reason 生成 SYSTEM 流水 + 幂等重复关闭）
                close_only = await client.post(
                    f"/internal/cs/admin/tickets/{t2_id}/close",
                    headers=admin_headers,
                    json={"reason": "已通过线下换新完结"},
                )
                assert close_only.status_code == 200
                assert close_only.json()["status"] == "CLOSED"
                assert close_only.json()["replies"][-1]["sender_type"] == "SYSTEM"
                assert "已通过线下换新完结" in close_only.json()["replies"][-1]["content"]

                close_again = await client.post(
                    f"/internal/cs/admin/tickets/{t2_id}/close",
                    headers=admin_headers,
                    json={},
                )
                assert close_again.status_code == 200
                assert close_again.json()["status"] == "CLOSED"
        finally:
            fastapi_app.dependency_overrides.clear()
            await engine.dispose()
