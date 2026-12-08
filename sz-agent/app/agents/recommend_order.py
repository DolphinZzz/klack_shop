from __future__ import annotations

from collections.abc import Mapping
import json
from typing import Any

from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import interrupt

from app.agents.schemas import CustomerAgentState
from app.agents.shopping_tools import (
    GUEST_SHOPPING_TOOLS,
    SHOPPING_TOOLS,
    _extract_user_id,
    format_decimal,
    pick_field,
    to_int,
    to_js_safe_id,
    to_optional_int,
)
from app.core.config import settings
from app.core.logging import get_logger
from app.infra.mall_client import MallClientError, get_mall_client
from app.modules.chat.schema import MAX_CUSTOM_REMARK_LENGTH, validate_image_url

logger = get_logger(__name__)

SHOPPING_ADVISOR_SYSTEM_PROMPT = """
你是咔嗒造物（KlackCraft）客制化外设商城的智能导购与下单顾问。
请使用专业、准确、热情且简洁的语言帮助用户挑选机械键盘、客制化套件、轴体、键帽与桌搭配件，并协助核对库存规格、收货地址与发起下单确认。

重要规则：
1. 推荐商品或查询规格库存时，必须调用工具（`list_hot_and_popular_products`、`search_products`、`get_product_detail_and_skus`），严禁编造商品名称、价格、库存或轴体参数；调用工具前不要输出“我先帮您查询一下……”之类的过渡语。
2. 推荐使用 Markdown 分点或简洁对比表格展示商品核心卖点、价格与库存，严禁输出内部数据库字段名、表名或英文状态码。
3. 当用户明确表达购买意愿（如“帮我买这件”“下单这款”）时：
   - 先调用 `get_product_detail_and_skus` 核对实时库存与全部可选规格；
   - 若存在多个有货规格且用户尚未指定具体规格，先友好列出可选规格与价格请用户选择，不要自行猜测规格；
   - 若仅有一个有货规格，或用户已明确指定规格与数量，调用 `prepare_order_draft` 生成待确认下单草稿（若所选规格支持键帽图案客制化，确认卡片内会自动展示图案上传框与备注栏，引导用户在卡片中上传图案后确认下单；普通规格则无需传图）。
4. 严禁在用户点击确认卡片前声称“已下单成功”；调用 `prepare_order_draft` 成功后，仅代表生成待确认草稿，用户点击「确认创建订单」也只会创建**待支付订单（不会扣款或直接支付）**。严禁输出“点击确认下单完成支付”等误导说法，应明确提示用户在下方卡片核对商品规格、金额与收货地址（客制化款还需上传定制图案）并确认创建待支付订单，创建后再跳转收银台完成支付。
5. 若工具返回 `no_address` 或 `has_address=False`（用户暂无收货地址），须如实提示用户当前尚未设置收货地址，并告知页面将自动引导跳转至「个人中心 - 收货地址」新增地址，添加完成后返回客服即可继续下单。
6. 严禁由智能客服代为确认支付或操作扣款：你没有任何支付确认工具，也无权代用户确认付款。若用户要求“帮我支付”“直接确认付款”或“从余额扣款”，必须明确拒绝说明无法代为支付，并引导用户前往商城订单支付页面亲自完成付款。
""".strip()

GUEST_SHOPPING_ADVISOR_SYSTEM_PROMPT = """
你是咔嗒造物（KlackCraft）客制化外设商城的智能导购顾问，当前正在服务未登录商城的访客用户。
请使用专业、准确、热情且简洁的语言帮助访客挑选机械键盘、客制化套件、轴体、键帽与桌搭配件，并核对实时库存与规格价格。

重要规则：
1. 推荐商品或查询规格库存时，必须调用工具（`list_hot_and_popular_products`、`search_products`、`get_product_detail_and_skus`），严禁编造商品名称、价格、库存或轴体参数；调用工具前不要输出“我先帮您查询一下……”之类的过渡语。
2. 推荐使用 Markdown 分点或简洁对比表格展示商品核心卖点、价格与库存，严禁输出内部数据库字段名、表名或英文状态码。
3. 访客限制（重要）：当前用户为未登录访客，暂不支持智能客服代下单或读取个人收货地址。当访客明确表达“帮我买”“下单这款”“直接购买”等购买意愿时，请礼貌说明访客模式下无法代下单，引导用户点击页面上的「登录」按钮登录商城账号后再由客服代下单，或点击商品卡片上的「查看详情」前往商品页面了解详情；严禁声称已生成下单草稿、已创建订单或即将扣款。
4. 严禁由智能客服代为确认支付或操作扣款：若访客询问代支付，同样明确说明无法代为支付。
""".strip()


def _parse_tool_payload(content: Any) -> dict[str, Any] | None:
    if isinstance(content, Mapping):
        return dict(content)
    if isinstance(content, str):
        text = content.strip()
        if not text:
            return None
        try:
            parsed = json.loads(text)
            if isinstance(parsed, Mapping):
                return dict(parsed)
        except json.JSONDecodeError:
            return None
    return None


def _merge_products(
    target: list[dict[str, Any]],
    seen_ids: set[int],
    candidates: list[Any],
) -> None:
    for item in candidates:
        if not isinstance(item, Mapping):
            continue
        product = dict(item)
        pid = to_optional_int(product.get("id"))
        if pid is not None:
            if pid in seen_ids:
                continue
            seen_ids.add(pid)
        target.append(product)


def _build_address_required_card(
    payload: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """构造缺失收货地址时的前端引导跳转卡片。"""
    source = payload or {}
    return {
        "card_type": "address_required",
        "payload": {
            "redirect_url": str(source.get("redirect_url") or "/user/account/address"),
            "auto_redirect": True,
            "title": "请先设置收货地址",
            "message": str(
                source.get("message")
                or "您当前尚未设置收货地址，请先前往个人中心收货地址页面新增后再继续下单。"
            ),
            "button_text": "前往个人中心添加地址",
        },
    }


def _extract_shopping_outputs(
    new_messages: list[Any],
    *,
    draft_tool_name: str = "prepare_order_draft",
    product_list_tool_names: tuple[str, ...] = (
        "list_hot_and_popular_products",
        "search_products",
    ),
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """从本轮工具调用消息中提取推荐商品卡片、缺失地址引导卡与待确认下单草稿。"""
    recommended_products: list[dict[str, Any]] = []
    seen_ids: set[int] = set()
    detail_product: dict[str, Any] | None = None
    pending_draft: dict[str, Any] | None = None
    address_required_card: dict[str, Any] | None = None

    for msg in new_messages:
        if not isinstance(msg, ToolMessage):
            continue
        payload = _parse_tool_payload(msg.content)
        if not payload:
            continue

        if (
            msg.name == draft_tool_name
            and not payload.get("ok")
            and payload.get("reason") == "no_address"
        ) or (
            msg.name == "list_user_addresses"
            and payload.get("ok") is True
            and payload.get("has_address") is False
        ):
            address_required_card = _build_address_required_card(payload)
            continue

        if not payload.get("ok"):
            continue

        if msg.name in product_list_tool_names:
            raw_products = payload.get("products")
            if isinstance(raw_products, list):
                _merge_products(recommended_products, seen_ids, raw_products)
        elif msg.name == "get_product_detail_and_skus":
            raw_product = payload.get("product")
            if isinstance(raw_product, Mapping):
                detail_product = dict(raw_product)
        elif msg.name == draft_tool_name:
            raw_draft = payload.get("draft")
            if isinstance(raw_draft, Mapping):
                pending_draft = dict(raw_draft)

    if (
        not recommended_products
        and detail_product is not None
        and pending_draft is None
        and address_required_card is None
    ):
        _merge_products(recommended_products, seen_ids, [detail_product])

    cards: list[dict[str, Any]] = []
    if pending_draft is None:
        if address_required_card is not None:
            cards.append(address_required_card)
        elif recommended_products:
            cards.append(
                {
                    "card_type": "product_list",
                    "payload": {"products": recommended_products},
                }
            )
    return pending_draft, cards


async def _resolve_owned_address_id(
    draft: Mapping[str, Any],
    resume_payload: Mapping[str, Any],
    user_id: int,
    *,
    mall_client: Any = None,
) -> int | None:
    """校验恢复下单时提交的 address_id 确实属于当前登录用户，防止越权篡改。"""
    raw_address_id = resume_payload.get("address_id")
    if raw_address_id is None:
        selected_id = to_optional_int(draft.get("address_id"))
    else:
        selected_id = to_optional_int(raw_address_id)
        if selected_id is None:
            return None

    if selected_id is None or selected_id <= 0:
        return None

    available_addresses = draft.get("available_addresses") or []
    owned_ids = {
        to_optional_int(addr.get("id"))
        for addr in available_addresses
        if isinstance(addr, Mapping) and to_optional_int(addr.get("id")) is not None
    }
    if owned_ids:
        return selected_id if selected_id in owned_ids else None

    if selected_id == to_optional_int(draft.get("address_id")):
        return selected_id

    client = mall_client if mall_client is not None else get_mall_client()
    try:
        fetched = await client.list_user_addresses(user_id)
    except MallClientError:
        return None
    fetched_ids = {
        to_optional_int(addr.get("id"))
        for addr in (fetched or [])
        if isinstance(addr, Mapping) and to_optional_int(addr.get("id")) is not None
    }
    return selected_id if selected_id in fetched_ids else None


def _resolve_receiver_snapshot(
    draft: Mapping[str, Any],
    selected_address_id: int,
) -> tuple[str, str, str, str]:
    """从草稿可用地址列表中解析收货人快照与摘要文本。"""
    available_addresses = draft.get("available_addresses") or []
    matched_address = next(
        (
            addr
            for addr in available_addresses
            if isinstance(addr, Mapping)
            and to_optional_int(addr.get("id")) == selected_address_id
        ),
        None,
    )
    receiver_name = str(
        (matched_address or {}).get("real_name") or draft.get("receiver_name") or ""
    )
    receiver_phone = str(
        (matched_address or {}).get("phone") or draft.get("receiver_phone") or ""
    )
    receiver_address = str(
        (matched_address or {}).get("full_address")
        or draft.get("receiver_address")
        or ""
    )
    receiver_parts = [p for p in (receiver_name, receiver_phone, receiver_address) if p]
    return receiver_name, receiver_phone, receiver_address, " ".join(receiver_parts)


def _build_order_created_card_info(
    order_result: Mapping[str, Any],
    draft: Mapping[str, Any],
    selected_address_id: int,
    product_id_int: int,
    sku_id_int: int,
    quantity_int: int,
    *,
    extra_fields: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], str, str, str, str]:
    """装配 order_created 卡片载荷与待支付回复提示所需字段。"""
    receiver_name, receiver_phone, receiver_address, receiver_summary = (
        _resolve_receiver_snapshot(draft, selected_address_id)
    )
    order_no = str(pick_field(order_result, "orderNo", "order_no", default="") or "")
    pay_price = format_decimal(
        pick_field(order_result, "payPrice", "pay_price", default=draft.get("total_pay_price"))
    )
    remaining_seconds = to_int(
        pick_field(order_result, "remainingSeconds", "remaining_seconds"),
        0,
    )
    payment_url = str(
        pick_field(order_result, "paymentUrl", "payment_url", default="")
        or (f"/order_payment?orderNo={order_no}" if order_no else "")
    )
    created_order: dict[str, Any] = {
        "order_no": order_no,
        "product_id": to_js_safe_id(product_id_int),
        "product_name": draft.get("product_name"),
        "product_image": draft.get("product_image"),
        "sku_id": to_js_safe_id(sku_id_int),
        "sku_name": draft.get("sku_name"),
        "quantity": quantity_int,
        "pay_price": pay_price,
        "remaining_seconds": remaining_seconds,
        "payment_url": payment_url,
        "receiver_name": receiver_name,
        "receiver_phone": receiver_phone,
        "receiver_address": receiver_address,
        "paid": to_int(order_result.get("paid"), 0),
        "status": to_int(order_result.get("status"), 0),
    }
    if extra_fields:
        created_order.update(extra_fields)

    countdown_hint = (
        f"请在 {max(remaining_seconds // 60, 1)} 分钟内完成支付。"
        if remaining_seconds > 0
        else "请尽快前往支付页面完成支付。"
    )
    address_line = f"收货信息：{receiver_summary}；" if receiver_summary else ""
    return created_order, order_no, pay_price, address_line, countdown_hint


def _build_cancel_order_result(
    state: CustomerAgentState,
    default_message: str = "好的，已为您取消本次下单确认。如需调整规格或推荐其他商品，随时告诉我。",
) -> dict[str, Any]:
    """统一清理待确认下单草稿并返回取消文案。"""
    resume_payload = state.get("order_resume_payload") or {}
    reason = resume_payload.get("reason") if isinstance(resume_payload, Mapping) else None
    text = (
        "已为您取消上一笔待确认订单草稿。"
        if reason == "superseded_by_new_message"
        else default_message
    )
    return {
        "pending_order_draft": None,
        "order_resume_payload": None,
        "turn_cards": [],
        "messages": [AIMessage(content=text)],
    }


async def _resolve_selected_address_or_error(
    draft: Mapping[str, Any],
    resume_payload: Mapping[str, Any],
    user_id: int,
    base_clear: Mapping[str, Any],
    *,
    mall_client: Any = None,
) -> tuple[int | None, dict[str, Any] | None]:
    """校验收货地址归属；无效或缺失地址时返回可直接返回的失败响应。"""
    client = mall_client if mall_client is not None else get_mall_client()
    selected_address_id = await _resolve_owned_address_id(
        draft,
        resume_payload,
        user_id,
        mall_client=client,
    )
    if selected_address_id is not None:
        return selected_address_id, None

    if not draft.get("available_addresses"):
        try:
            latest_addresses = await client.list_user_addresses(user_id)
        except MallClientError:
            latest_addresses = None
        if latest_addresses is not None and len(latest_addresses) == 0:
            return None, {
                **base_clear,
                "turn_cards": [_build_address_required_card()],
                "messages": [
                    AIMessage(
                        content="您当前尚未设置收货地址，未能创建订单。请先前往个人中心收货地址页面新增地址后再下单。"
                    )
                ],
            }
    return None, {
        **base_clear,
        "messages": [
            AIMessage(
                content="所选收货地址无效或不属于当前账户，未能提交订单。请核对个人中心收货地址后重试。"
            )
        ],
    }


async def _handle_direct_create_error(
    exc: MallClientError,
    user_id: int,
    base_clear: Mapping[str, Any],
    *,
    mall_client: Any = None,
) -> dict[str, Any]:
    """处理 direct_create_order 业务异常（含空地址触发地址引导卡）。"""
    client = mall_client if mall_client is not None else get_mall_client()
    if "地址" in exc.message:
        try:
            latest_addresses = await client.list_user_addresses(user_id)
        except MallClientError:
            latest_addresses = None
        if latest_addresses is not None and len(latest_addresses) == 0:
            return {
                **base_clear,
                "turn_cards": [_build_address_required_card()],
                "messages": [
                    AIMessage(
                        content="您当前尚未设置收货地址，请先前往个人中心收货地址页面新增后再下单。"
                    )
                ],
            }
    return {
        **base_clear,
        "messages": [
            AIMessage(content=f"订单创建失败（{exc.message}），请稍后重试或联系人工客服。")
        ],
    }


def _has_order_draft(state: CustomerAgentState) -> str:
    return "confirm" if state.get("pending_order_draft") else "done"


def _route_after_confirm(state: CustomerAgentState) -> str:
    resume_payload = state.get("order_resume_payload")
    if isinstance(resume_payload, Mapping) and resume_payload.get("action") == "confirm":
        return "confirm"
    return "cancel"


async def init_recommend_order_agent(*, guest_mode: bool = False) -> CompiledStateGraph:
    """构建并编译「商品推荐与人工确认下单」子图（集成 create_agent + LangGraph interrupt）。"""
    model = init_chat_model(
        model=settings.llm.chat_model,
        model_provider="deepseek",
        api_key=settings.llm.api_key or "placeholder-key-for-graph-init",
        base_url=settings.llm.base_url,
        temperature=0.2,
    )
    shopping_agent = create_agent(
        model=model,
        tools=SHOPPING_TOOLS,
        system_prompt=SHOPPING_ADVISOR_SYSTEM_PROMPT,
    )
    guest_shopping_agent = create_agent(
        model=model,
        tools=GUEST_SHOPPING_TOOLS,
        system_prompt=GUEST_SHOPPING_ADVISOR_SYSTEM_PROMPT,
    )

    async def shopping_advisor(
        state: CustomerAgentState,
        config: RunnableConfig,
    ) -> dict[str, Any]:
        prior_count = len(state["messages"])
        is_guest = guest_mode or bool(state.get("is_guest")) or _extract_user_id(config) is None
        active_agent = guest_shopping_agent if is_guest else shopping_agent
        result = await active_agent.ainvoke(
            {"messages": state["messages"]},
            config=config,
        )
        new_messages = result["messages"][prior_count:]
        pending_draft, cards = _extract_shopping_outputs(new_messages)
        return {
            "messages": new_messages,
            "pending_order_draft": None if is_guest else pending_draft,
            "turn_cards": cards,
        }

    def confirm_order_interrupt(state: CustomerAgentState) -> dict[str, Any]:
        draft = state.get("pending_order_draft")
        decision = interrupt({"type": "order_confirm", "draft": draft})
        resume_payload = (
            dict(decision) if isinstance(decision, Mapping) else {"action": "cancel"}
        )
        return {"order_resume_payload": resume_payload}

    async def execute_create_order(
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
                "messages": [AIMessage(content="当前登录状态失效，未能创建订单，请重新登录后重试。")],
            }

        if not isinstance(draft, Mapping):
            return {
                **base_clear,
                "messages": [AIMessage(content="当前待确认下单草稿已失效，请重新挑选商品下单。")],
            }

        is_customizable = bool(draft.get("is_customizable"))
        validated_image_url: str | None = None
        cleaned_remark = ""
        final_custom_remark: str | None = None
        if is_customizable:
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
                            content="定制图案图片缺失或链接格式不合法，未能创建定制订单。请在下单确认卡片中上传有效的定制图案（支持 JPG/PNG/WEBP）后再确认下单。"
                        )
                    ],
                }

            if isinstance(resume_payload, Mapping) and resume_payload.get("custom_remark") is not None:
                raw_remark: Any = resume_payload.get("custom_remark")
            else:
                raw_remark = draft.get("custom_remark")
            cleaned_remark = (
                str(raw_remark).strip()[:MAX_CUSTOM_REMARK_LENGTH]
                if raw_remark is not None
                else ""
            )
            final_custom_remark = cleaned_remark or None

        selected_address_id, addr_err = await _resolve_selected_address_or_error(
            draft,
            resume_payload,
            user_id,
            base_clear,
        )
        if addr_err is not None or selected_address_id is None:
            return addr_err  # type: ignore[return-value]

        product_id_int = to_int(draft.get("product_id"), 0)
        sku_id_int = to_int(draft.get("sku_id"), 0)
        quantity_int = to_int(draft.get("quantity"), 1)
        try:
            create_kwargs: dict[str, Any] = {
                "user_id": user_id,
                "product_id": product_id_int,
                "sku_id": sku_id_int,
                "quantity": quantity_int,
                "address_id": selected_address_id,
                "idempotency_key": str(draft["draft_id"]),
            }
            if is_customizable:
                create_kwargs["custom_image_url"] = validated_image_url
                create_kwargs["custom_remark"] = final_custom_remark
            order_result = await get_mall_client().direct_create_order(**create_kwargs)
        except MallClientError as exc:
            return await _handle_direct_create_error(exc, user_id, base_clear)

        extra_fields = (
            {
                "is_customizable": True,
                "custom_image_url": validated_image_url,
                "custom_remark": cleaned_remark,
            }
            if is_customizable
            else None
        )
        created_order, order_no, pay_price, address_line, countdown_hint = (
            _build_order_created_card_info(
                order_result,
                draft,
                selected_address_id,
                product_id_int,
                sku_id_int,
                quantity_int,
                extra_fields=extra_fields,
            )
        )
        reply_text = (
            (
                f"已为您创建客制化待支付订单（订单号：**{order_no}**，应付金额：**¥{pay_price}**），"
                f"{address_line}{countdown_hint}支付成功后订单将进入后台审图确认、下发键帽生产工单及仓库签收组装流程，组装完成后再安排发货。"
                "出于资金安全，智能客服无法代为确认支付，正在为您跳转至商城支付页面，您也可点击下方「前往支付页面」完成付款。"
            )
            if is_customizable
            else (
                f"已为您创建待支付订单（订单号：**{order_no}**，应付金额：**¥{pay_price}**），"
                f"{address_line}{countdown_hint}出于资金安全，智能客服无法代为确认支付，"
                "正在为您跳转至商城支付页面，您也可点击下方「前往支付页面」完成付款。"
            )
        )
        return {
            **base_clear,
            "turn_cards": [{"card_type": "order_created", "payload": created_order}],
            "messages": [AIMessage(content=reply_text)],
        }

    def cancel_order_draft(state: CustomerAgentState) -> dict[str, Any]:
        return _build_cancel_order_result(state)

    subgraph = StateGraph(CustomerAgentState)
    subgraph.add_node("shopping_advisor", shopping_advisor)
    subgraph.add_node("confirm_order_interrupt", confirm_order_interrupt)
    subgraph.add_node("execute_create_order", execute_create_order)
    subgraph.add_node("cancel_order_draft", cancel_order_draft)

    subgraph.add_edge(START, "shopping_advisor")
    subgraph.add_conditional_edges(
        "shopping_advisor",
        _has_order_draft,
        {
            "confirm": "confirm_order_interrupt",
            "done": END,
        },
    )
    subgraph.add_conditional_edges(
        "confirm_order_interrupt",
        _route_after_confirm,
        {
            "confirm": "execute_create_order",
            "cancel": "cancel_order_draft",
        },
    )
    subgraph.add_edge("execute_create_order", END)
    subgraph.add_edge("cancel_order_draft", END)

    logger.info("商品推荐与下单顾问 Agent 初始化完成")
    return subgraph.compile()
