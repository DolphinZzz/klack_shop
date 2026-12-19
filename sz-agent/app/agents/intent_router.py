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
- recommend_order：商品选购推荐、多款对比、价格/库存/在售款式查询、轴体或外观选购建议、选择或更换收货地址继续下单、直接下单购买，或询问如何完成支付/要求帮忙付款（当处于购物下单流程时）。注意：询问某款键盘/外设是否支持 Mac/Windows 系统、怎么切换系统、怎么连接或按键/开关/指示灯怎么用，属于 product_guide，不要误判为 recommend_order
- after_sales：订单状态、发货物流、退换货、退款及消费者权益保护或商城服务规则咨询
- product_guide：已购或在售键盘/外设的系统兼容性、功能与使用设置问题，包括：是否支持/兼容 Mac 或 Windows、怎么切换 Mac/Windows 系统、有线/2.4G/蓝牙连接与配对、模式开关与档位位置、组合键与多媒体功能、灯效调节、充电与电量查询、休眠唤醒、驱动下载、按键/指示灯/接口位置及使用故障排查等说明书类问题（不涉及询价、查库存、选购推荐与退换货）
- human_handoff：投诉、加急纠纷或用户明确要求转接人工客服
- chitchat：与具体商品选购或订单售后无直接关系的普通寒暄与日常聊天
- fallback：信息过少或完全超出商城服务范围、无法判断意图

多轮上下文继承规则：
- 当上一轮工作流为 product_guide（例如上一轮在咨询系统兼容或使用方法，或客服正在追问具体型号），且用户本轮仅回复产品型号/款式名称（如“V98Pro V3”）或补充使用现象，未出现询价、查库存、求推荐、购买下单、定制、退换货或转人工意图时，必须保持路由为 product_guide。
""".strip()

_NON_GUIDE_INTENT_RE = re.compile(
    r"(多少钱|价格|售价|优惠|折扣|预算|有货|库存|现货|缺货|推荐|选哪|哪款|对比|比较|"
    r"下单|购买|买一把|想买|要买|付款|支付|结算|购物车|收货地址|包邮|定制|图案|"
    r"退货|退款|换货|订单|物流|快递|发货|售后|人工|转人工|投诉)"
)
_MODEL_TOKEN_RE = re.compile(r"[a-zA-Z]{1,}[0-9]{1,}[a-zA-Z0-9_-]*|[0-9]{2,}[a-zA-Z]+")
_MODEL_REPLY_HINT_RE = re.compile(r"(型号|我的是|我用的|这款|那款|键盘)")


def is_product_guide_model_followup(query: str) -> bool:
    """判断本轮消息是否为 product_guide 多轮咨询中用户补充型号/设备的短回复（无导购/下单/售后新意图）。"""
    cleaned = (query or "").strip()
    if not cleaned or len(cleaned) > 40:
        return False
    if _NON_GUIDE_INTENT_RE.search(cleaned):
        return False
    if _MODEL_TOKEN_RE.search(cleaned):
        return True
    return bool(_MODEL_REPLY_HINT_RE.search(cleaned) and len(cleaned) <= 20)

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
