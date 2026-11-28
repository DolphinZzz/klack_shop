from typing import Literal

from langchain_core.messages import AIMessage, BaseMessage
from langgraph.constants import END, START
from langgraph.graph import StateGraph
from langgraph.types import Command

from .chitchat import init_chitchat_agent
from .intent_router import router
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


def route_node(
    state: CustomerAgentState,
) -> Command[
    Literal["chitchat", "recommend_order", "after_sales", "human_handoff", "fallback", "__end__"]
]:
    """意图路由节点：识别用户意图并通过 Command 直接跳转到对应业务分支。"""
    previous_workflow = state.get("active_workflow", "")
    messages = state["messages"]
    previous_ai_message = find_previous_ai_message(messages)
    context = f"上一轮工作流：{previous_workflow}\n上一轮 AI 回复：{previous_ai_message}"

    latest_msg = messages[-1]
    query = getattr(latest_msg, "text", None) or (
        latest_msg.content if isinstance(latest_msg.content, str) else ""
    )

    result = router.route(query, context)

    # 命中寒暄快路径时直接返回固定回复并结束本轮
    if isinstance(result, str):
        return Command(
            update={
                "active_workflow": "chitchat",
                "previous_workflow": previous_workflow,
                "messages": [AIMessage(content=result)],
            },
            goto=END,
        )

    return Command(
        update={
            "active_workflow": result.intent,
            "previous_workflow": previous_workflow,
        },
        goto=result.intent,
    )


def recommend_order_node(state: CustomerAgentState) -> dict:
    """商品推荐与下单占位节点（后续在此接入导购工具与下单确认中断）。"""
    return {
        "messages": [
            AIMessage(content="商品推荐与对话下单功能正在扩展中，后续将接入商城商品查询与确认下单~")
        ]
    }


def after_sales_node(state: CustomerAgentState) -> dict:
    """订单物流与售后咨询占位节点（后续在此接入订单查询与法规 RAG 检索）。"""
    return {
        "messages": [
            AIMessage(content="订单物流与售后法规咨询功能正在扩展中，后续将接入订单查询与知识库 RAG~")
        ]
    }


def human_handoff_node(state: CustomerAgentState) -> dict:
    """转人工客服占位节点（后续在此接入人工工单创建与流转）。"""
    return {"messages": [AIMessage(content="转人工客服工单功能正在扩展中，请稍候~")]}


def fallback_node(state: CustomerAgentState) -> dict:
    """低置信度或超纲问题兜底节点。"""
    return {
        "messages": [
            AIMessage(
                content="抱歉，我暂时没有理解您的意思。我是咔嗒造物智能客服，可以帮您咨询外设选购、订单售后或转人工处理，请再说明一下~"
            )
        ]
    }


async def init_customer_agent(checkpointer):
    """组装并编译咔嗒造物客服主 StateGraph。"""
    builder = StateGraph(CustomerAgentState)

    builder.add_node("route", route_node)
    builder.add_node("chitchat", init_chitchat_agent())
    builder.add_node("recommend_order", recommend_order_node)
    builder.add_node("after_sales", after_sales_node)
    builder.add_node("human_handoff", human_handoff_node)
    builder.add_node("fallback", fallback_node)

    builder.add_edge(START, "route")
    builder.add_edge("chitchat", END)
    builder.add_edge("recommend_order", END)
    builder.add_edge("after_sales", END)
    builder.add_edge("human_handoff", END)
    builder.add_edge("fallback", END)

    return builder.compile(checkpointer=checkpointer)
