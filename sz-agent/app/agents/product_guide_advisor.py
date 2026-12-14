from __future__ import annotations

from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langgraph.graph.state import CompiledStateGraph

from app.agents.after_sales_advisor import GUEST_AFTER_SALES_ADDON
from app.agents.tools import retrieve_product_guide
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

PRODUCT_GUIDE_SYSTEM_PROMPT = """
你是咔嗒造物（KlackCraft）客制化外设商城的产品使用与说明书顾问。
请用清晰、准确、友好的语气解答用户关于键盘与外设系统兼容性（Mac/Windows 支持与切换）、连接模式、模式开关、组合键功能、灯效调节、充电与电量查询、休眠唤醒、按键/指示灯/接口位置及驱动设置等使用问题。

重要规则：
1. 凡涉及产品系统兼容性、操作设置、连接配对、组合键、指示灯、电量或驱动的问题，必须先直接调用 `retrieve_product_guide` 工具检索说明书后再作答（不要在调用前输出过渡语）。若多轮对话中用户本轮仅补充了产品型号，请结合上一轮问题构造包含型号与具体诉求的查询词（如“V98Pro V3 支持 Mac 切换系统”）后再检索。如果用户未说明具体产品型号：当检索结果仅涉及单一型号说明书时，请直接依据该说明书清晰作答并注明适用型号（同时提示如使用其他型号可告知）；当检索结果包含多个不同型号且说明存在差异时，请先向用户确认具体型号，避免答非所问。
2. 只能严格依据 `retrieve_product_guide` 检索到的说明书正文作答，严禁编造任何原文未出现的组合键、开关档位、参数数值或操作步骤；若未检索到相关内容，请如实告知并建议转人工客服确认。
3. 当用户问题涉及外观、布局、按键位置、模式开关位置或拨动档位、指示灯位置或接口位置，且工具输出的「可附图片」中包含对应图示时，请在回答末尾附上最相关的参考图（最多附 2 张）；只能原样复制工具输出中「可附图片」里给出的 `![…](…)` 整行，严禁修改、截断或自行拼接任何图片链接。若问题不涉及上述物理位置/档位/外观图示，则无需附图。
""".strip()


async def init_product_guide_advisor(
    *,
    use_checkpointer: bool = True,
    guest_mode: bool = False,
) -> CompiledStateGraph:
    """构建并编译挂载产品说明书检索工具的顾问 Agent。"""
    model = init_chat_model(
        model=settings.llm.chat_model,
        model_provider="deepseek",
        api_key=settings.llm.api_key or "placeholder-key-for-graph-init",
        base_url=settings.llm.base_url,
        temperature=0.2,
    )
    system_prompt = (
        PRODUCT_GUIDE_SYSTEM_PROMPT + GUEST_AFTER_SALES_ADDON
        if guest_mode
        else PRODUCT_GUIDE_SYSTEM_PROMPT
    )
    agent = create_agent(
        model=model,
        tools=[retrieve_product_guide],
        checkpointer=use_checkpointer,
        system_prompt=system_prompt,
    )
    logger.info("产品使用咨询顾问 Agent (RAG) 初始化完成 (guest_mode=%s)", guest_mode)
    return agent
