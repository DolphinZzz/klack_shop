from __future__ import annotations

from collections.abc import Mapping
import re
from typing import Any

from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import interrupt

from app.agents.recommend_order import (
    _build_cancel_order_result,
    _build_order_created_card_info,
    _extract_shopping_outputs,
    _handle_direct_create_error,
    _has_order_draft,
    _resolve_selected_address_or_error,
    _route_after_confirm,
)
from app.agents.schemas import CustomerAgentState
from app.agents.shopping_tools import (
    CUSTOM_ORDER_TOOLS,
    GUEST_CUSTOM_ORDER_TOOLS,
    _extract_user_id,
    to_int,
    to_optional_int,
)
from app.core.config import settings
from app.core.logging import get_logger
from app.infra.mall_client import MallClientError, get_mall_client
from app.modules.chat.schema import MAX_CUSTOM_REMARK_LENGTH, validate_image_url

logger = get_logger(__name__)

_GUEST_CUSTOM_ORDER_INTENT_RE = re.compile(
    r"(下单|购买|买这|买一|我要买|帮我买|立即买|提交订单|创建订单|确认订单|直接买|上传|传图|发图)"
)
_NEGATED_ORDER_RE = re.compile(r"(先不买|不买了|不下单|暂不买)")

CUSTOM_KEYCAP_ADVISOR_SYSTEM_PROMPT = """
你是咔嗒造物（KlackCraft）客制化外设商城的键帽图案客制化导购与定制下单顾问。
请使用专业、准确、热情且简洁的语言，引导用户挑选支持键帽图案客制化的键盘商品与 SKU，接收定制图案与备注并协助生成待确认定制下单草稿。

重要规则：
1. 查询支持客制化的商品与 SKU 实时库存时，必须调用工具（`list_customizable_products`、`get_product_detail_and_skus`），严禁编造商品名称、价格、库存或定制支持情况；严禁输出内部数据库字段名、表名或英文状态码。
2. 只有标记支持客制化的具体 SKU 才能进行图案定制下单；若用户选中了普通不支持定制的 SKU，必须礼貌说明并列出该商品支持定制的其他 SKU 请用户确认。
3. 当用户明确表达定制购买意愿并选定支持定制的 SKU 时：
   - 先调用 `get_product_detail_and_skus` 核对实时库存与可选规格；
   - 若存在多个支持定制的有货规格且用户未指定具体规格，先列出支持定制的可选规格与价格请用户选择，不要自行猜测规格；
   - 一旦规格明确，即可调用 `prepare_custom_order_draft` 生成定制下单草稿，并引导用户在下方「核对订单信息」确认卡片中上传键帽定制图案、填写选填备注并核对收货地址后确认下单（无需让用户先在普通聊天框发图）。
4. 严禁在用户点击确认卡片前声称“已下单成功”；调用 `prepare_custom_order_draft` 成功后，仅代表生成待确认草稿，用户点击「确认创建订单」只会创建**待支付订单（不会扣款或直接支付）**。订单支付成功后将自动进入后台审图确认、下发键帽生产工单及仓库签收组装流程，组装完成后再安排整机发货。
5. 若工具返回 `no_address` 或 `has_address=False`（用户暂无收货地址），须如实提示用户当前尚未设置收货地址，并告知页面将自动引导跳转至「个人中心 - 收货地址」新增地址。
6. 严禁由智能客服代为确认支付或操作扣款；若用户要求代为付款，明确拒绝并引导前往商城收银台亲自完成支付。
""".strip()

GUEST_CUSTOM_KEYCAP_ADVISOR_SYSTEM_PROMPT = """
你是咔嗒造物（KlackCraft）客制化外设商城的键帽图案客制化导购顾问，当前正在服务未登录商城的访客用户。
请使用专业、准确、热情且简洁的语言，向访客介绍哪些键盘与规格支持键帽图案客制化，并核对实时库存与规格价格。

重要规则：
1. 查询支持客制化的商品与 SKU 信息时，必须调用工具（`list_customizable_products`、`get_product_detail_and_skus`），严禁编造商品名称、价格或库存。
2. 访客限制（重要）：当前用户为未登录访客，不支持上传定制图案、读取个人收货地址或发起定制下单。当访客尝试上传图案或表达“帮我定制下单”“买这把定制键盘”“直接下单”等购买意图时，请礼貌说明访客模式无法上传图案与代下单，引导用户点击页面上的「登录」按钮登录商城账号后再进行定制下单；严禁声称已生成下单草稿、已创建订单或即将扣款。
3. 严禁由智能客服代为确认支付或操作扣款。
""".strip()


def _resolve_latest_uploaded_image(state: CustomerAgentState) -> str | None:
    """优先从本轮最新用户消息或会话累计上传列表中提取最近一张合法定制图片 URL。"""
    for msg in reversed(state.get("messages") or []):
        if isinstance(msg, HumanMessage):
            msg_imgs = (msg.additional_kwargs or {}).get("image_urls")
            if isinstance(msg_imgs, list):
                for raw_url in reversed(msg_imgs):
                    if isinstance(raw_url, str) and raw_url.strip():
                        try:
                            return validate_image_url(raw_url)
                        except ValueError:
                            continue
            break

    uploaded = state.get("uploaded_custom_images")
    if isinstance(uploaded, list):
        for raw_url in reversed(uploaded):
            if isinstance(raw_url, str) and raw_url.strip():
                try:
                    return validate_image_url(raw_url)
                except ValueError:
                    continue
    return None


def _build_guest_login_required_card() -> dict[str, Any]:
    """构造访客尝试定制下单或传图时的登录引导卡片。"""
    return {
        "card_type": "login_required",
        "payload": {
            "redirect_url": "/login",
            "title": "登录后解锁键帽客制化下单",
            "message": "当前为访客模式，登录商城账号后即可上传定制图案、确认定制草稿并跟踪制作进度。",
            "button_text": "立即登录",
        },
    }


def _should_emit_guest_login_card(
    state: CustomerAgentState,
    new_messages: list[Any],
    pending_draft: Mapping[str, Any] | None,
    cards: list[dict[str, Any]],
) -> bool:
    """判断访客是否尝试上传定制图片或发起定制下单，从而提取 login_required 卡片。"""
    if pending_draft is not None:
        return True

    if _resolve_latest_uploaded_image(state) is not None:
        return True

    for msg in new_messages:
        if isinstance(msg, ToolMessage) and msg.name in (
            "prepare_custom_order_draft",
            "list_user_addresses",
        ):
            return True

    latest_user_text = ""
    for msg in reversed(state.get("messages") or []):
        if isinstance(msg, HumanMessage):
            latest_user_text = (
                getattr(msg, "text", None)
                or (msg.content if isinstance(msg.content, str) else "")
            )
            break

    if (
        latest_user_text
        and _GUEST_CUSTOM_ORDER_INTENT_RE.search(latest_user_text)
        and not _NEGATED_ORDER_RE.search(latest_user_text)
    ):
        return True

    if not cards:
        for msg in reversed(new_messages):
            if isinstance(msg, AIMessage) and not getattr(msg, "tool_calls", None):
                ai_text = (
                    getattr(msg, "text", None)
                    or (msg.content if isinstance(msg.content, str) else "")
                )
                if "登录" in ai_text and (
                    "访客" in ai_text or "请先登录" in ai_text or "登录后" in ai_text
                ):
                    return True
                break

    return False


async def init_custom_keycap_order_agent(*, guest_mode: bool = False) -> CompiledStateGraph:
    """构建并编译「键帽图案客制化导购与确认下单」子图（支持自动绑图、卡片补传与访客隔离）。"""
    model = init_chat_model(
        model=settings.llm.chat_model,
        model_provider="deepseek",
        api_key=settings.llm.api_key or "placeholder-key-for-graph-init",
        base_url=settings.llm.base_url,
        temperature=0.2,
    )
    custom_agent = create_agent(
        model=model,
        tools=CUSTOM_ORDER_TOOLS,
        system_prompt=CUSTOM_KEYCAP_ADVISOR_SYSTEM_PROMPT,
    )
    guest_custom_agent = create_agent(
        model=model,
        tools=GUEST_CUSTOM_ORDER_TOOLS,
        system_prompt=GUEST_CUSTOM_KEYCAP_ADVISOR_SYSTEM_PROMPT,
    )

    async def custom_advisor(
        state: CustomerAgentState,
        config: RunnableConfig,
    ) -> dict[str, Any]:
        prior_count = len(state["messages"])
        is_guest = (
            guest_mode
            or bool(state.get("is_guest"))
            or _extract_user_id(config) is None
        )
        if is_guest and _resolve_latest_uploaded_image(state) is not None:
            return {
                "messages": [
                    AIMessage(
                        content="当前为访客模式，上传定制图案和键帽客制化下单需要绑定您的商城账号。请先登录商城账号后再上传图案或发起定制下单～"
                    )
                ],
                "pending_order_draft": None,
                "turn_cards": [_build_guest_login_required_card()],
            }

        active_agent = guest_custom_agent if is_guest else custom_agent
        result = await active_agent.ainvoke(
            {"messages": state["messages"]},
            config=config,
        )
        new_messages = list(result["messages"][prior_count:])
        pending_draft, cards = _extract_shopping_outputs(
            new_messages,
            draft_tool_name="prepare_custom_order_draft",
            product_list_tool_names=("list_customizable_products",),
        )

        if is_guest:
            if _should_emit_guest_login_card(state, new_messages, pending_draft, cards):
                if not any(
                    isinstance(card, Mapping) and card.get("card_type") == "login_required"
                    for card in cards
                ):
                    cards.append(_build_guest_login_required_card())
                if pending_draft is not None and not any(
                    isinstance(m, AIMessage) and "登录" in str(m.content)
                    for m in new_messages
                ):
                    new_messages = [
                        AIMessage(
                            content="当前为访客模式，键帽图案上传与定制下单需要登录商城账号。请点击下方「立即登录」后继续～"
                        )
                    ]
            return {
                "messages": new_messages,
                "pending_order_draft": None,
                "turn_cards": cards,
            }

        if pending_draft is not None:
            latest_image = _resolve_latest_uploaded_image(state)
            if not pending_draft.get("custom_image_url"):
                pending_draft["custom_image_url"] = latest_image
            pending_draft["is_customizable"] = True
            pending_draft.setdefault("custom_remark", "")

        return {
            "messages": new_messages,
            "pending_order_draft": pending_draft,
            "turn_cards": cards,
        }

    def confirm_custom_order_interrupt(state: CustomerAgentState) -> dict[str, Any]:
        draft = state.get("pending_order_draft")
        decision = interrupt({"type": "order_confirm", "draft": draft})
        resume_payload = (
            dict(decision) if isinstance(decision, Mapping) else {"action": "cancel"}
        )
        return {"order_resume_payload": resume_payload}

    async def execute_create_custom_order(
        state: CustomerAgentState,
        config: RunnableConfig,
    ) -> dict[str, Any]:
        draft = state.get("pending_order_draft")
        resume_payload = state.get("order_resume_payload") or {}
        base_clear = {
            "pending_order_draft": None,
            "order_resume_payload": None,
            "turn_cards": [],
        }

        user_id = _extract_user_id(config) or to_optional_int(state.get("user_id"))
        if user_id is None or user_id <= 0:
            return {
                **base_clear,
                "messages": [AIMessage(content="当前登录状态失效，未能创建定制订单，请重新登录后重试。")],
            }

        if not isinstance(draft, Mapping):
            return {
                **base_clear,
                "messages": [AIMessage(content="当前待确认定制草稿已失效，请重新挑选定制商品下单。")],
            }

        # 强制校验最终定制图片 URL：若恢复参数显式携带 custom_image_url（含空串/非法协议）则以之为准，绝不绕过
        raw_image_url = (
            resume_payload.get("custom_image_url")
            if isinstance(resume_payload, Mapping)
            and resume_payload.get("custom_image_url") is not None
            else draft.get("custom_image_url")
        )
        try:
            validated_image_url = validate_image_url(raw_image_url)  # type: ignore[arg-type]
        except ValueError:
            return {
                **base_clear,
                "messages": [
                    AIMessage(
                        content="定制图案图片缺失或链接格式不合法，未能创建定制订单。请重新上传有效的定制图案（支持 JPG/PNG/WEBP）后再确认下单。"
                    )
                ],
            }

        mall_client = get_mall_client()
        selected_address_id, addr_err = await _resolve_selected_address_or_error(
            draft,
            resume_payload,
            user_id,
            base_clear,
            mall_client=mall_client,
        )
        if addr_err is not None or selected_address_id is None:
            return addr_err  # type: ignore[return-value]

        if isinstance(resume_payload, Mapping) and resume_payload.get("custom_remark") is not None:
            raw_remark: Any = resume_payload.get("custom_remark")
        else:
            raw_remark = draft.get("custom_remark")
        cleaned_remark = (
            str(raw_remark).strip()[:MAX_CUSTOM_REMARK_LENGTH]
            if raw_remark is not None
            else ""
        )
        final_custom_remark: str | None = cleaned_remark or None

        product_id_int = to_int(draft.get("product_id"), 0)
        sku_id_int = to_int(draft.get("sku_id"), 0)
        quantity_int = to_int(draft.get("quantity"), 1)
        try:
            order_result = await mall_client.direct_create_order(
                user_id=user_id,
                product_id=product_id_int,
                sku_id=sku_id_int,
                quantity=quantity_int,
                address_id=selected_address_id,
                idempotency_key=str(draft["draft_id"]),
                custom_image_url=validated_image_url,
                custom_remark=final_custom_remark,
            )
        except MallClientError as exc:
            return await _handle_direct_create_error(
                exc,
                user_id,
                base_clear,
                mall_client=mall_client,
            )

        created_order, order_no, pay_price, address_line, countdown_hint = (
            _build_order_created_card_info(
                order_result,
                draft,
                selected_address_id,
                product_id_int,
                sku_id_int,
                quantity_int,
                extra_fields={
                    "is_customizable": True,
                    "custom_image_url": validated_image_url,
                    "custom_remark": cleaned_remark,
                },
            )
        )
        return {
            **base_clear,
            "turn_cards": [{"card_type": "order_created", "payload": created_order}],
            "messages": [
                AIMessage(
                    content=(
                        f"已为您创建客制化待支付订单（订单号：**{order_no}**，应付金额：**¥{pay_price}**），"
                        f"{address_line}{countdown_hint}支付成功后订单将进入后台审图确认、下发键帽生产工单及仓库签收组装流程，组装完成后再安排整机发货。"
                        "出于资金安全，智能客服无法代为确认支付，正在为您跳转至商城支付页面，您也可点击下方「前往支付页面」完成付款。"
                    )
                )
            ],
        }

    def cancel_custom_order_draft(state: CustomerAgentState) -> dict[str, Any]:
        return _build_cancel_order_result(
            state,
            default_message="好的，已为您取消本次客制化下单确认。如需更换定制规格、调整图案或查看其他定制键盘，随时告诉我。",
        )

    subgraph = StateGraph(CustomerAgentState)
    subgraph.add_node("custom_advisor", custom_advisor)
    subgraph.add_node("confirm_custom_order_interrupt", confirm_custom_order_interrupt)
    subgraph.add_node("execute_create_custom_order", execute_create_custom_order)
    subgraph.add_node("cancel_custom_order_draft", cancel_custom_order_draft)

    subgraph.add_edge(START, "custom_advisor")
    subgraph.add_conditional_edges(
        "custom_advisor",
        _has_order_draft,
        {
            "confirm": "confirm_custom_order_interrupt",
            "done": END,
        },
    )
    subgraph.add_conditional_edges(
        "confirm_custom_order_interrupt",
        _route_after_confirm,
        {
            "confirm": "execute_create_custom_order",
            "cancel": "cancel_custom_order_draft",
        },
    )
    subgraph.add_edge("execute_create_custom_order", END)
    subgraph.add_edge("cancel_custom_order_draft", END)

    logger.info("键帽图案客制化下单顾问 Agent 初始化完成")
    return subgraph.compile()
