from typing import Literal

from langgraph.graph import MessagesState
from pydantic import BaseModel, Field

# 智能客服主图路由意图常量
Intent = Literal[
    "chitchat",
    "recommend_order",
    "after_sales",
    "human_handoff",
    "fallback",
]


class RouteResult(BaseModel):
    """意图识别结构化输出模型。"""

    intent: Intent = Field(description="本轮消息应该进入的工作流分支")
    reason: str = Field(description="判定该意图的简短理由")


class CustomerAgentState(MessagesState):
    """咔嗒造物智能客服主图共享状态。"""

    previous_workflow: str
    active_workflow: str
