import re
from typing import Literal

from langchain.chat_models import init_chat_model
from langchain_core.messages import HumanMessage, SystemMessage

from app.core.config import settings
from app.core.logging import get_logger

from .schemas import RouteResult

logger = get_logger(__name__)

SYSTEM_PROMPT = """
你是咔嗒造物（KlackCraft）客制化外设商城的智能客服意图识别节点，请判断用户本轮消息应该交给哪个工作流处理。

intent 只能从以下选项中选择：
- custom_keycap_order：用户询问键盘/键帽图案定制、查询哪些商品/SKU 支持客制化、上传图案图片进行定制下单、或在定制流程中继续选择定制规格/提交图片/修改定制备注
- recommend_order：外设商品咨询、推荐、规格/轴体对比、库存价格查询、选择或更换收货地址继续下单、直接下单购买，或询问如何完成支付/要求帮忙付款（当处于购物下单流程时）
- after_sales：订单状态、发货物流、退换货、退款及消费者权益保护或商城服务规则咨询
- product_guide：已购或在售键盘/外设的使用与设置问题，如有线/2.4G/蓝牙连接与配对、模式开关、组合键功能、灯效调节、充电与电量、休眠唤醒、驱动下载、按键/指示灯含义等说明书类问题（不涉及选购比较与退换货）
- human_handoff：投诉、加急纠纷或用户明确要求转接人工客服
- chitchat：与具体商品选购或订单售后无直接关系的普通寒暄与日常聊天
- fallback：信息过少或完全超出商城服务范围、无法判断意图
""".strip()

# 基于正则匹配的轻量寒暄快速通道，命中后无需请求大模型即可秒回
SocialIntent = Literal["greeting", "thanks", "goodbye"]

SOCIAL_PATTERNS: dict[SocialIntent, tuple[str, ...]] = {
    "greeting": (
        r"(你|您)?好(呀|啊|哦)?",
        r"嗨",
        r"哈喽",
        r"hello",
        r"hi",
        r"在吗",
    ),
    "thanks": (
        r"谢谢(你|您)?",
        r"多谢(你|您)?",
        r"感谢(你|您)?",
        r"辛苦了",
    ),
    "goodbye": (
        r"再见",
        r"拜拜",
        r"先这样",
        r"没事了",
    ),
}

SOCIAL_RESPONSES: dict[SocialIntent, str] = {
    "greeting": "您好！我是咔嗒造物（KlackCraft）智能客服，可以帮您挑选客制化外设、查询订单发货或解答售后规则，请问有什么可以帮您？",
    "thanks": "不客气～后续有外设选购、订单查询或售后问题都可以随时找我。",
    "goodbye": "好的，祝您使用愉快！需要帮助时随时回来找我～",
}


def normalize_message(message: str) -> str:
    """清洗标点符号与空白并转为小写，便于寒暄正则匹配。"""
    return re.sub(r"[\s，。！？、,.!?~～]+", "", message or "").lower()


def match_social_intent(message: str) -> SocialIntent | None:
    """判断消息是否命中纯寒暄规则，命中则返回对应寒暄类型。"""
    normalized = normalize_message(message)
    if not normalized:
        return None
    for intent, patterns in SOCIAL_PATTERNS.items():
        if any(re.fullmatch(pattern, normalized) for pattern in patterns):
            return intent
    return None


def response_by_social_intent(intent: SocialIntent) -> str:
    """返回寒暄类型对应的固定欢迎/告别文案。"""
    return SOCIAL_RESPONSES[intent]


class IntentRouter:
    """兼顾正则秒回与大模型结构化分类的意图路由器。"""

    def __init__(self) -> None:
        self._route_model = None

    @property
    def route_model(self):
        """延迟初始化绑定结构化输出且标记 nostream 的路由模型，避免影响流式输出。"""
        if self._route_model is None:
            model = init_chat_model(
                model=settings.llm.chat_model,
                model_provider="deepseek",
                api_key=settings.llm.api_key,
                base_url=settings.llm.base_url,
                temperature=0,
            )
            self._route_model = model.with_structured_output(RouteResult).with_config(
                {"tags": ["nostream"]}
            )
        return self._route_model

    def route(self, query: str, context: str) -> str | RouteResult:
        """优先尝试寒暄规则快路径，未命中则调用大模型返回意图结果。"""
        social_intent = match_social_intent(query)
        if social_intent:
            logger.info("命中寒暄快路径: %s", social_intent)
            return response_by_social_intent(social_intent)

        try:
            result: RouteResult = self.route_model.invoke(
                [
                    SystemMessage(content=SYSTEM_PROMPT),
                    HumanMessage(content=f"用户问题：{query}\n历史上下文：{context}\n"),
                ]
            )
        except Exception as exc:
            logger.warning("意图识别异常，降级为 fallback: %s", exc)
            result = RouteResult(intent="fallback", reason="意图识别出现异常")

        logger.info("意图识别完成: intent=%s, reason=%s", result.intent, result.reason)
        return result


# 单例路由器，供主图编排节点直接调用
router = IntentRouter()
