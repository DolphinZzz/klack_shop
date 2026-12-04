from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, SystemMessage
from langgraph.graph import StateGraph

from app.core.config import settings
from app.core.logging import get_logger

from .schemas import CustomerAgentState

logger = get_logger(__name__)

SYSTEM_MESSAGE = """
你是咔嗒造物（KlackCraft）客制化外设商城的智能客服，负责处理与具体商品导购、订单售后无直接关系的普通聊天。

要求：
1. 回复友好、自然，控制在两句话以内。
2. 不编造个人经历、实时资讯或系统不具备的能力。
3. 每次回复自然引导用户回到外设选购、下单或订单售后咨询。
4. 超出商城服务范围时，如实礼貌说明。
""".strip()

# 连续闲聊最大轮次上限，防止对话长期偏离商城服务主题
MAX_COUNT = 2


class ChitchatState(CustomerAgentState):
    """闲聊子图状态，额外记录连续闲聊轮次。"""

    chitchat_count: int


class ChitChatWorkflow:
    """支持连续闲聊轮次控制的对话子图工作流。"""

    def __init__(self) -> None:
        self._model = None

    @property
    def model(self):
        """延迟初始化用于生成自然闲聊回复的对话模型。"""
        if self._model is None:
            self._model = init_chat_model(
                model=settings.llm.chat_model,
                model_provider="deepseek",
                api_key=settings.llm.api_key,
                base_url=settings.llm.base_url,
                temperature=0.5,
            )
        return self._model

    def chitchat(self, state: ChitchatState) -> dict:
        """执行闲聊节点：检查连续闲聊上限并在超限时拉回业务主线。"""
        count = state.get("chitchat_count", 0)

        # 上一轮走的不是闲聊分支，则重新从 0 计数
        if state.get("previous_workflow") != "chitchat":
            count = 0

        if count >= MAX_COUNT:
            logger.info("连续闲聊次数达到上限，返回固定业务引导语")
            return {
                "messages": [
                    AIMessage(
                        content="我主要协助处理咔嗒造物商城的外设选购推荐、订单物流查询与售后服务，请告诉我您需要了解哪方面的商品或订单~"
                    )
                ]
            }

        logger.info("执行闲聊对话节点，当前连续轮次: %s", count)
        response = self.model.invoke([SystemMessage(content=SYSTEM_MESSAGE), *state["messages"]])
        return {
            "messages": [response],
            "chitchat_count": count + 1,
        }

    def build_chitchat_graph(self, *, use_checkpointer: bool = True):
        """构建并编译带有独立局部状态的闲聊子图。"""
        builder = StateGraph(ChitchatState)
        builder.add_node("chitchat", self.chitchat)
        builder.set_entry_point("chitchat")
        builder.set_finish_point("chitchat")
        return builder.compile(checkpointer=use_checkpointer)


def init_chitchat_agent(*, use_checkpointer: bool = True):
    """初始化并返回编译后的闲聊子图。"""
    return ChitChatWorkflow().build_chitchat_graph(use_checkpointer=use_checkpointer)
