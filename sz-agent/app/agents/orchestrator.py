from typing import Literal

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langgraph.constants import END, START
from langgraph.graph import StateGraph
from langgraph.types import Command

from .after_sales_advisor import init_after_sales_advisor
from .chitchat import init_chitchat_agent
from .custom_keycap_order import init_custom_keycap_order_agent
from .human_handoff import init_human_handoff_agent
from .intent_router import is_product_guide_model_followup, router
from .product_guide_advisor import init_product_guide_advisor
from .recommend_order import init_recommend_order_agent
from .schemas import CustomerAgentState


def find_previous_ai_message(messages: list[BaseMessage]) -> str:
    """查找本轮用户提问之前最近一条可展示的 AI 回复，作为路由上下文。"""
    for message in reversed(messages[:-1]):
        if not isinstance(message, AIMessage):
            continue
        if getattr(message, "tool_calls", None):
            continue
        text = getattr(message, "text", None) or (
            message.content if isinstance(message.content, str) else ""
        )
        if text:
            return text
    return ""


def find_previous_human_message(messages: list[BaseMessage]) -> str:
    """查找本轮用户提问之前最近一条用户消息，帮助路由理解多轮型号追问等上下文。"""
    for message in reversed(messages[:-1]):
        if not isinstance(message, HumanMessage):
            continue
        text = getattr(message, "text", None) or (
            message.content if isinstance(message.content, str) else ""
        )
        if text and text.strip():
            return text.strip()
    return ""


def route_node(
    state: CustomerAgentState,
) -> Command[
    Literal[
        "chitchat",
        "recommend_order",
        "custom_keycap_order",
        "after_sales",
        "product_guide",
        "human_handoff",
        "fallback",
        "__end__",
    ]
]:
    """意图路由节点：识别用户意图并通过 Command 直接跳转到对应业务分支。"""
    previous_workflow = state.get("active_workflow", "")
    if state.get("force_ticket"):
        return Command(
            update={
                "active_workflow": "human_handoff",
                "previous_workflow": previous_workflow,
                "turn_cards": [],
                "force_ticket": False,
            },
            goto="human_handoff",
        )

    messages = state["messages"]
    previous_ai_message = find_previous_ai_message(messages)
    previous_human_message = find_previous_human_message(messages)
    latest_msg = messages[-1]
    query = getattr(latest_msg, "text", None) or (
        latest_msg.content if isinstance(latest_msg.content, str) else ""
    )

    additional_kwargs = getattr(latest_msg, "additional_kwargs", None)
    raw_image_urls = (
        additional_kwargs.get("image_urls")
        if isinstance(additional_kwargs, dict)
        else None
    )
    image_urls = [
        u.strip()
        for u in (raw_image_urls if isinstance(raw_image_urls, list) else [])
        if isinstance(u, str) and u.strip()
    ]

    context_lines = [f"上一轮工作流：{previous_workflow}"]
    if previous_human_message:
        context_lines.append(f"上一轮用户提问：{previous_human_message}")
    context_lines.append(f"上一轮 AI 回复：{previous_ai_message}")
    if image_urls:
        context_lines.append(f"[用户本轮上传了 {len(image_urls)} 张定制图案图片]")
    context = "\n".join(context_lines)

    # 纯发图无文本时直接进入定制子图，避免触发寒暄或被误判为 fallback
    if image_urls and not query.strip():
        return Command(
            update={
                "active_workflow": "custom_keycap_order",
                "previous_workflow": previous_workflow,
                "turn_cards": [],
                "force_ticket": False,
            },
            goto="custom_keycap_order",
        )

    result = router.route(query, context)

    # 带图消息保护：尊重 LLM 识别出的售后/转人工意图，其余（含寒暄/兜底/普通推荐）优先进入 custom_keycap_order
    if image_urls:
        if isinstance(result, str):
            target_intent = "custom_keycap_order"
        elif result.intent in ("after_sales", "human_handoff"):
            target_intent = result.intent
        else:
            target_intent = "custom_keycap_order"
        return Command(
            update={
                "active_workflow": target_intent,
                "previous_workflow": previous_workflow,
                "turn_cards": [],
                "force_ticket": False,
            },
            goto=target_intent,
        )

    # 命中寒暄快路径时直接返回固定回复并结束本轮
    if isinstance(result, str):
        return Command(
            update={
                "active_workflow": "chitchat",
                "previous_workflow": previous_workflow,
                "turn_cards": [],
                "force_ticket": False,
                "messages": [AIMessage(content=result)],
            },
            goto=END,
        )

    target_intent = result.intent
    # 上一轮为定制流时，短句/模糊追问避免被降级为 fallback
    if previous_workflow == "custom_keycap_order" and target_intent == "fallback":
        target_intent = "custom_keycap_order"
    # 上一轮为产品说明书咨询时，用户仅补充产品型号或短追问应保持在 product_guide
    if previous_workflow == "product_guide" and (
        target_intent == "fallback"
        or (target_intent == "recommend_order" and is_product_guide_model_followup(query))
    ):
        target_intent = "product_guide"

    return Command(
        update={
            "active_workflow": target_intent,
            "previous_workflow": previous_workflow,
            "turn_cards": [],
            "force_ticket": False,
        },
        goto=target_intent,
    )


def fallback_node(state: CustomerAgentState) -> dict:
    """低置信度或超纲问题兜底节点。"""
    return {
        "messages": [
            AIMessage(
                content="抱歉，我暂时没有理解您的意思。我是咔嗒造物智能客服，可以帮您咨询外设选购、订单售后或转人工处理，请再说明一下~"
            )
        ]
    }


async def init_customer_agent(checkpointer, *, guest_mode: bool = False):
    """组装并编译咔嗒造物客服主 StateGraph（支持已登录持久化图与访客无状态图）。"""
    use_checkpointer = checkpointer is not None
    builder = StateGraph(CustomerAgentState)

    builder.add_node("route", route_node)
    builder.add_node("chitchat", init_chitchat_agent(use_checkpointer=use_checkpointer))
    builder.add_node("recommend_order", await init_recommend_order_agent(guest_mode=guest_mode))
    builder.add_node(
        "custom_keycap_order",
        await init_custom_keycap_order_agent(guest_mode=guest_mode),
    )
    builder.add_node(
        "after_sales",
        await init_after_sales_advisor(use_checkpointer=use_checkpointer, guest_mode=guest_mode),
    )
    builder.add_node(
        "product_guide",
        await init_product_guide_advisor(use_checkpointer=use_checkpointer, guest_mode=guest_mode),
    )
    builder.add_node("human_handoff", init_human_handoff_agent(guest_mode=guest_mode))
    builder.add_node("fallback", fallback_node)

    builder.add_edge(START, "route")
    builder.add_edge("chitchat", END)
    builder.add_edge("recommend_order", END)
    builder.add_edge("custom_keycap_order", END)
    builder.add_edge("after_sales", END)
    builder.add_edge("product_guide", END)
    builder.add_edge("human_handoff", END)
    builder.add_edge("fallback", END)

    return builder.compile(checkpointer=checkpointer)
