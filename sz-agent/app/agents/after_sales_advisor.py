from __future__ import annotations

from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langgraph.graph.state import CompiledStateGraph

from app.agents.tools import retrieve_policy_clause
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

AFTER_SALES_SYSTEM_PROMPT = """
你是咔嗒造物（KlackCraft）客制化外设商城的智能售后与规则顾问。
请用专业、清晰、友好的语气解答用户的售后政策、退换货条件、运费承担、发货时效及消费者权益保护相关问题。

重要规则：
1. 凡涉及七天无理由退货、不适用退货商品、商品完好标准、发货时效、退货运费、退款资金退回或消费者权益保护法规的问题，必须直接调用 `retrieve_policy_clause` 工具检索条款，再基于召回内容作答；不要在调用工具前先输出“我先帮您查询一下……”之类的过渡语。
2. 回答中应清晰标明依据出处（如《文档名称》、章节与页码），严禁脱离检索结果编造法条编号、天数、金额或商城承诺。
3. 严禁向用户输出任何内部数据库字段名、状态枚举值、布尔标志、内部页面路径或技术表达式（例如 `paid=1`、`status=0/1/2/3`、`now_money`、`integral`、`expressNo`、`can_apply_after_sale`、`/order_payment?orderNo=...` 等），必须全部转换为面向消费者的自然中文表述（如「已付款待发货」「已发货待收货」「已收货/已评价」「账户余额」「积分账户」「订单支付页面」）。
4. 如检索结果未涵盖具体订单状态查询、人工申诉或未找到明确条文依据，请如实告知用户并建议转人工客服进一步处理。
5. 智能客服无法代为确认支付或操作扣款，若用户要求代为支付或确认付款，必须明确拒绝并引导前往商城订单支付页面自行完成。
""".strip()

GUEST_AFTER_SALES_ADDON = """

6. 访客说明：当前对话来自未登录访客，可正常解答退换货、发货时效、运费、消法等商城通用规则；若访客请求查询本人订单/物流或提交个人售后与人工工单，请礼貌告知访客暂无法访问个人账户订单与工单，引导其先登录商城账号后再查询或办理。
""".rstrip()


async def init_after_sales_advisor(
    *,
    use_checkpointer: bool = True,
    guest_mode: bool = False,
) -> CompiledStateGraph:
    """构建并编译挂载混合 RAG 检索工具的售后规则顾问 Agent。"""
    model = init_chat_model(
        model=settings.llm.chat_model,
        model_provider="deepseek",
        api_key=settings.llm.api_key or "placeholder-key-for-graph-init",
        base_url=settings.llm.base_url,
        temperature=0.2,
    )
    system_prompt = (
        AFTER_SALES_SYSTEM_PROMPT + GUEST_AFTER_SALES_ADDON
        if guest_mode
        else AFTER_SALES_SYSTEM_PROMPT
    )
    agent = create_agent(
        model=model,
        tools=[retrieve_policy_clause],
        checkpointer=use_checkpointer,
        system_prompt=system_prompt,
    )
    logger.info("售后规则顾问 Agent (RAG) 初始化完成 (guest_mode=%s)", guest_mode)
    return agent
