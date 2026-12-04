from __future__ import annotations

import json
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.types import Command
from pydantic import ValidationError

import app.modules.chat_thread.models  # noqa: F401
from app.agents.intent_router import IntentRouter
from app.agents.schemas import CustomerAgentState, RouteResult
from app.core.config import settings
from app.modules.chat.schema import ChatRequest, ChatResumeRequest
from app.modules.chat.service import ChatService
from app.modules.chat_thread.schemas import ChatMessageResponse
from app.modules.chat_thread.service import ChatThreadService
from app.modules.client_compat.router import ClientChatBody, ClientResumeBody, list_session_messages_compat, ClientActor
from app.modules.guest_chat.service import GuestChatService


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


def test_chat_and_client_body_image_url_validation():
    """验证 ChatRequest / ClientChatBody 支持纯图片消息、限制最多 3 张、并拦截非法协议与空消息。"""
    tid = uuid4()

    req_img_only = ChatRequest(thread_id=tid, message="", image_urls=["/oss/custom_keycap/1.png"])
    assert req_img_only.message == ""
    assert req_img_only.image_urls == ["/oss/custom_keycap/1.png"]

    body_img_only = ClientChatBody(image_urls=["https://cdn.example.com/keycap.webp"])
    assert body_img_only.message == ""
    assert body_img_only.image_urls == ["https://cdn.example.com/keycap.webp"]

    body_three = ClientChatBody(
        message="请帮我定制",
        image_urls=[
            "/oss/custom_keycap/1.png",
            "http://localhost:8080/2.jpg",
            "https://cdn.example.com/3.png",
        ],
    )
    assert len(body_three.image_urls) == 3

    # 空消息 + 空图片列表必须失败
    with pytest.raises(ValidationError):
        ChatRequest(thread_id=tid, message="", image_urls=[])
    with pytest.raises(ValidationError):
        ClientChatBody(message="   ", image_urls=[])

    # 超过 3 张图片必须失败
    with pytest.raises(ValidationError):
        ChatRequest(
            thread_id=tid,
            message="定制",
            image_urls=["/1.png", "/2.png", "/3.png", "/4.png"],
        )
    with pytest.raises(ValidationError):
        ClientChatBody(
            message="定制",
            image_urls=["/1.png", "/2.png", "/3.png", "/4.png"],
        )

    # 非法协议 / 空 URL / 危险路径 / 空白或控制字符 / 超长 URL 必须失败
    for bad_url in (
        "javascript:alert(1)",
        "data:image/png;base64,iVBORw0KGgo=",
        "file:///etc/passwd",
        "//evil.example.com/x.png",
        "/\\evil.com/a.png",
        "/",
        "https://",
        "https://cdn.example.com/a b.png",
        "https://cdn.example.com/a\nb.png",
        "https://cdn.example.com/a\x7fb.png",
        "",
        "   ",
        "/" + "a" * 512,
    ):
        with pytest.raises(ValidationError):
            ChatRequest(thread_id=tid, message="看图", image_urls=[bad_url])
        with pytest.raises(ValidationError):
            ClientChatBody(message="看图", image_urls=[bad_url])


def test_resume_request_custom_fields_and_url_validation():
    """验证 ChatResumeRequest / ClientResumeBody 校验 custom_image_url 与透传 custom_remark。"""
    tid = uuid4()

    valid_req = ChatResumeRequest(
        thread_id=tid,
        action="confirm",
        address_id=101,
        custom_image_url="/oss/custom_keycap/final.png",
        custom_remark="空格键居中印刷",
    )
    assert valid_req.custom_image_url == "/oss/custom_keycap/final.png"
    assert valid_req.custom_remark == "空格键居中印刷"

    valid_compat = ClientResumeBody(
        action="confirm",
        custom_image_url="https://cdn.example.com/custom.png",
        custom_remark="樱花粉配色",
    )
    assert valid_compat.custom_image_url == "https://cdn.example.com/custom.png"
    assert valid_compat.custom_remark == "樱花粉配色"

    # 允许不传 custom_image_url；空白 remark 归一化为 ""（显式清空草稿备注），未传时为 None
    plain_req = ChatResumeRequest(thread_id=tid, action="cancel", custom_remark="   ")
    assert plain_req.custom_image_url is None
    assert plain_req.custom_remark == ""
    omitted_req = ChatResumeRequest(thread_id=tid, action="cancel")
    assert omitted_req.custom_remark is None

    # custom_remark 边界校验：500 字允许，501 字拒绝
    exact_500 = "注" * 500
    assert ChatResumeRequest(thread_id=tid, action="confirm", custom_remark=exact_500).custom_remark == exact_500
    assert ClientResumeBody(action="confirm", custom_remark=f"  {exact_500}  ").custom_remark == exact_500

    over_500 = "注" * 501
    with pytest.raises(ValidationError):
        ChatResumeRequest(thread_id=tid, action="confirm", custom_remark=over_500)
    with pytest.raises(ValidationError):
        ClientResumeBody(action="confirm", custom_remark=over_500)

    for bad_url in (
        "javascript:alert(1)",
        "data:image/png;base64,abc",
        "/\\evil.com/a.png",
        "/",
        "https://cdn.example.com/a b.png",
        "https://cdn.example.com/a\nb.png",
        "",
        "/" + "x" * 512,
    ):
        with pytest.raises(ValidationError):
            ChatResumeRequest(thread_id=tid, action="confirm", custom_image_url=bad_url)
        with pytest.raises(ValidationError):
            ClientResumeBody(action="confirm", custom_image_url=bad_url)


def test_intent_schema_state_and_router_prompt_include_custom_keycap_order():
    """验证 Intent 枚举、CustomerAgentState 字段及 IntentRouter 提示词包含 custom_keycap_order。"""
    route_res = RouteResult(intent="custom_keycap_order", reason="用户想定制键盘键帽图案")
    assert route_res.intent == "custom_keycap_order"
    assert "uploaded_custom_images" in CustomerAgentState.__annotations__

    captured_messages = []

    class FakeRouteModel:
        def invoke(self, messages):
            captured_messages.extend(messages)
            return RouteResult(intent="custom_keycap_order", reason="包含定制意图")

    router = IntentRouter()
    with patch.object(IntentRouter, "route_model", new=FakeRouteModel()):
        result = router.route("", "上一轮工作流：custom_keycap_order")

    assert isinstance(result, RouteResult)
    assert result.intent == "custom_keycap_order"
    assert captured_messages
    assert "custom_keycap_order" in captured_messages[0].content


@pytest.mark.asyncio
async def test_chat_service_image_message_state_merge_and_resume_forwarding():
    """验证 ChatService.chat_stream 构建带 image_urls 的 HumanMessage、去重合并状态及 resume 透传。"""
    tid = uuid4()
    session = AsyncMock()

    async def empty_stream():
        if False:
            yield {}

    snapshot_before = SimpleNamespace(
        interrupts=(),
        tasks=(),
        values={
            "uploaded_custom_images": [
                "/oss/custom_keycap/0.png",
                "/oss/custom_keycap/1.png",
            ]
        },
    )
    snapshot_after = SimpleNamespace(
        interrupts=(),
        tasks=(),
        values={"turn_cards": []},
    )

    fake_agent = MagicMock()
    fake_agent.aget_state = AsyncMock(side_effect=[snapshot_before, snapshot_before, snapshot_after])
    fake_agent.astream_events = AsyncMock(return_value=empty_stream())

    service = ChatService(session, fake_agent)
    with patch.object(service.repository, "required_owner", AsyncMock(return_value=object())):
        events = [
            ev
            async for ev in service.chat_stream(
                1001,
                ChatRequest(
                    thread_id=tid,
                    message="",
                    image_urls=[
                        "/oss/custom_keycap/1.png",
                        "/oss/custom_keycap/2.png",
                    ],
                ),
            )
        ]

    assert events[-1].event == "done"
    assert events[-1].data == "END"

    call_args = fake_agent.astream_events.await_args.args
    graph_input = call_args[0]
    sent_msg = graph_input["messages"][0]
    assert isinstance(sent_msg, HumanMessage)
    assert sent_msg.content == "我已上传定制图案，请帮我确认"
    assert sent_msg.additional_kwargs == {
        "image_urls": ["/oss/custom_keycap/1.png", "/oss/custom_keycap/2.png"]
    }
    assert graph_input["uploaded_custom_images"] == [
        "/oss/custom_keycap/0.png",
        "/oss/custom_keycap/1.png",
        "/oss/custom_keycap/2.png",
    ]

    # 验证 resume_stream 透传 custom_image_url 与 custom_remark
    pending_snapshot = SimpleNamespace(
        interrupts=(SimpleNamespace(value={"type": "order_confirm", "draft": {"product_id": 1}}),),
        tasks=(),
        values={},
    )
    fake_agent_resume = MagicMock()
    fake_agent_resume.aget_state = AsyncMock(side_effect=[pending_snapshot, snapshot_after])
    fake_agent_resume.astream_events = AsyncMock(return_value=empty_stream())

    resume_service = ChatService(session, fake_agent_resume)
    with patch.object(resume_service.repository, "required_owner", AsyncMock(return_value=object())):
        resume_events = [
            ev
            async for ev in resume_service.resume_stream(
                1001,
                ChatResumeRequest(
                    thread_id=tid,
                    action="confirm",
                    address_id="99",
                    custom_image_url="/oss/custom_keycap/2.png",
                    custom_remark="加急制作",
                ),
            )
        ]

    assert resume_events[-1].data == "END"
    resume_cmd = fake_agent_resume.astream_events.await_args.args[0]
    assert isinstance(resume_cmd, Command)
    assert resume_cmd.resume == {
        "action": "confirm",
        "address_id": "99",
        "reason": None,
        "custom_image_url": "/oss/custom_keycap/2.png",
        "custom_remark": "加急制作",
    }


@pytest.mark.asyncio
async def test_history_replay_extracts_image_urls_in_thread_service_and_compat_router():
    """验证 ChatThreadService.get_chat_history 与 list_session_messages_compat 正确提取 image_urls。"""
    tid = uuid4()
    snapshot = SimpleNamespace(
        interrupts=(),
        tasks=(),
        values={
            "messages": [
                HumanMessage(
                    content="我已上传定制图案，请帮我确认",
                    additional_kwargs={"image_urls": ["/oss/custom_keycap/1.png"]},
                ),
                AIMessage(content="已收到您的定制图案，请选择支持的键盘型号～"),
            ]
        },
    )

    fake_agent = MagicMock()
    fake_agent.aget_state = AsyncMock(return_value=snapshot)

    session = AsyncMock()
    thread_service = ChatThreadService(session, fake_agent)
    with patch.object(thread_service.repository, "required_owner", AsyncMock(return_value=object())):
        history = await thread_service.get_chat_history(1001, tid)

    assert len(history.messages) == 2
    assert isinstance(history.messages[0], ChatMessageResponse)
    assert history.messages[0].role == "user"
    assert history.messages[0].image_urls == ["/oss/custom_keycap/1.png"]
    assert history.messages[1].role == "assistant"
    assert history.messages[1].image_urls == []

    # 校验 client_compat/router.py#list_session_messages_compat 输出
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    fake_thread = SimpleNamespace(
        id=tid,
        user_id=1001,
        title="定制键盘",
        created_at=now,
        updated_at=now,
    )
    fake_request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(agent=fake_agent)))

    with patch(
        "app.modules.client_compat.router.ChatThreadRepository.required_owner",
        AsyncMock(return_value=fake_thread),
    ):
        compat_resp = await list_session_messages_compat(
            session_id=tid,
            request=fake_request,
            actor=ClientActor(user_id=1001),
            session=session,
        )

    assert compat_resp["messages"][0]["image_urls"] == ["/oss/custom_keycap/1.png"]
    assert compat_resp["messages"][1]["image_urls"] == []


@pytest.mark.asyncio
async def test_guest_chat_service_rejects_image_urls_with_login_required_and_history_has_image_urls():
    """验证访客传入 image_urls 时拒绝执行定制图/建单，直接返回 login_required 卡片；历史消息带 image_urls: []。"""
    sid = uuid4()
    session_record = {
        "id": str(sid),
        "title": "新会话",
        "status": "ACTIVE",
        "active_workflow": "",
        "previous_workflow": "",
        "chitchat_count": 0,
        "messages": [
            {
                "id": "m1",
                "role": "user",
                "content": "你好",
                "cards": [],
                "created_at": "2026-12-04T00:00:00+00:00",
            }
        ],
        "created_at": "2026-12-04T00:00:00+00:00",
        "updated_at": "2026-12-04T00:00:00+00:00",
    }

    fake_store = MagicMock()
    fake_store.get_session = AsyncMock(return_value=session_record)
    fake_store.save_session = AsyncMock()
    fake_store.get_ttl = AsyncMock(return_value=3600)

    fake_guest_agent = MagicMock()
    fake_guest_agent.astream_events = AsyncMock(
        side_effect=AssertionError("访客带图消息不应调用 guest_agent")
    )

    guest_service = GuestChatService(fake_store, fake_guest_agent)

    # 1. 历史消息序列化包含 image_urls: []
    hist = await guest_service.get_messages_response("guest_001", sid)
    assert hist["messages"][0]["image_urls"] == []

    # 2. 带 image_urls 的访客对话直接返回 login_required 卡片
    sse_events = [
        ev
        async for ev in guest_service.chat_stream(
            "guest_001",
            sid,
            "",
            image_urls=["/oss/custom_keycap/1.png"],
        )
    ]

    fake_guest_agent.astream_events.assert_not_awaited()
    cards = [ev.data for ev in sse_events if ev.event == "card"]
    assert len(cards) == 1
    assert cards[0]["card_type"] == "login_required"
    assert sse_events[-1].event == "done"
    assert sse_events[-1].data == "END"


@pytest.mark.asyncio
async def test_client_compat_http_image_forwarding_and_guest_rejection():
    """验证 client_compat HTTP 路由：拦截非法图片 URL、访客传图返回 login_required、登录用户透传 image_urls 与定制 resume 参数。"""
    from datetime import datetime, timezone

    from fastapi.sse import ServerSentEvent

    from app.infra.database import get_session
    from app.main import app as fastapi_app
    from app.modules.chat_thread.models import ChatThread

    sid = uuid4()
    secret = settings.app.internal_secret
    now = datetime.now(timezone.utc)
    fake_thread = ChatThread(
        id=sid,
        user_id=1001,
        title="新会话",
        created_at=now,
        updated_at=now,
    )
    guest_record = {
        "id": str(sid),
        "title": "新会话",
        "status": "ACTIVE",
        "active_workflow": "",
        "previous_workflow": "",
        "chitchat_count": 0,
        "messages": [],
        "created_at": now.isoformat(),
        "updated_at": now.isoformat(),
    }

    fake_session = AsyncMock()

    async def override_get_session():
        yield fake_session

    captured_chat_requests: list[ChatRequest] = []
    captured_resume_requests: list[ChatResumeRequest] = []

    async def fake_chat_stream(self, user_id: int, req: ChatRequest):
        captured_chat_requests.append(req)
        yield ServerSentEvent(data="收到定制图", event="message")
        yield ServerSentEvent(data="END", event="done")

    async def fake_resume_stream(self, user_id: int, req: ChatResumeRequest):
        captured_resume_requests.append(req)
        yield ServerSentEvent(data="已确认定制下单", event="message")
        yield ServerSentEvent(data="END", event="done")

    fake_store = MagicMock()
    fake_store.get_session = AsyncMock(return_value=guest_record)
    fake_store.save_session = AsyncMock()

    fake_guest_agent = MagicMock()
    fake_guest_agent.astream_events = AsyncMock(
        side_effect=AssertionError("访客传图不应调用 guest_agent")
    )

    _MISSING = object()
    saved_state = {
        attr: getattr(fastapi_app.state, attr, _MISSING)
        for attr in ("redis", "agent", "guest_agent")
    }
    fastapi_app.dependency_overrides[get_session] = override_get_session
    fastapi_app.state.redis = MagicMock()
    fastapi_app.state.agent = MagicMock()
    fastapi_app.state.guest_agent = fake_guest_agent

    try:
        with (
            patch(
                "app.modules.client_compat.router.GuestChatStore",
                return_value=fake_store,
            ),
            patch(
                "app.modules.client_compat.router.ChatThreadRepository.required_owner",
                AsyncMock(return_value=fake_thread),
            ),
            patch(
                "app.modules.client_compat.router.ChatService.get_pending_interrupt",
                AsyncMock(return_value={"interrupt_type": "order_confirm", "payload": {}}),
            ),
            patch(
                "app.modules.client_compat.router.ChatService.chat_stream",
                new=fake_chat_stream,
            ),
            patch(
                "app.modules.client_compat.router.ChatService.resume_stream",
                new=fake_resume_stream,
            ),
        ):
            transport = httpx.ASGITransport(app=fastapi_app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # 1. 非法协议在路由入参校验直接 422
                bad_resp = await client.post(
                    f"/internal/cs/client/sessions/{sid}/chat/stream",
                    headers={"X-Internal-Secret": secret, "X-User-Id": "1001"},
                    json={"image_urls": ["javascript:alert(1)"]},
                )
                assert bad_resp.status_code == 422

                # 2. 访客发纯图片消息返回 login_required 卡片
                guest_resp = await client.post(
                    f"/internal/cs/client/sessions/{sid}/chat/stream",
                    headers={"X-Internal-Secret": secret, "X-Guest-Id": "guest_img_01"},
                    json={"image_urls": ["/oss/custom_keycap/1.png"]},
                )
                assert guest_resp.status_code == 200
                guest_frames = _parse_sse_json_frames(guest_resp.text)
                guest_cards = [d for ev, d in guest_frames if ev == "card"]
                assert len(guest_cards) == 1
                assert guest_cards[0]["card_type"] == "login_required"

                # 3. 登录用户纯图片消息透传 image_urls 给 ChatService
                user_resp = await client.post(
                    f"/internal/cs/client/sessions/{sid}/chat/stream",
                    headers={"X-Internal-Secret": secret, "X-User-Id": "1001"},
                    json={"image_urls": ["/oss/custom_keycap/1.png"]},
                )
                assert user_resp.status_code == 200
                assert len(captured_chat_requests) == 1
                assert captured_chat_requests[0].message == ""
                assert captured_chat_requests[0].image_urls == ["/oss/custom_keycap/1.png"]

                # 4. 登录用户恢复确认透传 custom_image_url 与 custom_remark
                resume_resp = await client.post(
                    f"/internal/cs/client/sessions/{sid}/resume/stream",
                    headers={"X-Internal-Secret": secret, "X-User-Id": "1001"},
                    json={
                        "action": "confirm",
                        "address_id": "55",
                        "custom_image_url": "/oss/custom_keycap/final.png",
                        "custom_remark": "加急定制",
                    },
                )
                assert resume_resp.status_code == 200
                assert len(captured_resume_requests) == 1
                assert captured_resume_requests[0].custom_image_url == "/oss/custom_keycap/final.png"
                assert captured_resume_requests[0].custom_remark == "加急定制"
    finally:
        fastapi_app.dependency_overrides.clear()
        for attr, prev_val in saved_state.items():
            if prev_val is _MISSING:
                if hasattr(fastapi_app.state, attr):
                    delattr(fastapi_app.state, attr)
            else:
                setattr(fastapi_app.state, attr, prev_val)

