from __future__ import annotations

import re
from typing import Any, Literal
from uuid import UUID

from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, Field

from app.agents.schemas import CustomerAgentState
from app.agents.shopping_tools import _extract_user_id, to_optional_int
from app.core.config import settings
from app.core.logging import get_logger
from app.infra.database import AsyncSessionFactory
from app.modules.tickets.service import TicketService

logger = get_logger(__name__)

_ORDER_NO_RE = re.compile(r"\b(?:ORDER|KC)[A-Za-z0-9]{6,40}\b", re.IGNORECASE)
_GENERIC_HANDOFF_RE = re.compile(
    r"^(?:请?帮我)?(?:转接?|找|联系)?人工(?:客服|处理|服务)?[。！!~～]*$"
)

TICKET_EXTRACT_PROMPT = """
你是咔嗒造物（KlackCraft）客制化外设商城的工单整理助手。
请根据用户与智能客服的对话内容，提炼一张供人工售后专员快速接手的结构化工单：
1. category 只能从以下 5 个枚举值中选 1 个：
   - order_issue：订单状态、发货催单、物流异常、拦截修改订单
   - after_sale：退货、换货、退款、维修、质量问题
   - product_consult：商品规格、轴体、兼容性或选购问题
   - complaint：投诉、纠纷、服务不满
   - other：其他无法归类问题
2. title：不超过 40 个字，简洁准确概括用户核心诉求（禁止包含“工单”“转人工”等废话）。
3. summary：1~3 句客观摘要，汇总用户问题背景、已核对的关键信息与需要人工处理的具体事项；严禁出现内部数据库字段名或英文状态码。
4. related_order_no：仅当对话中明确出现真实订单号（如 ORDER... 或 KC...）时填写，未提及则必须返回 null，严禁编造。
""".strip()


class TicketExtractionResult(BaseModel):
    """转人工工单结构化摘要模型。"""

    category: Literal[
        "order_issue",
        "after_sale",
        "product_consult",
        "complaint",
        "other",
    ] = Field(default="other", description="工单分类枚举")
    title: str = Field(description="不超过40字的工单标题")
    summary: str = Field(description="工单前情摘要")
    related_order_no: str | None = Field(default=None, description="关联真实订单号")


def _extract_text(message: BaseMessage) -> str:
    text_val = getattr(message, "text", None)
    if isinstance(text_val, str) and text_val.strip():
        return text_val.strip()
    content = getattr(message, "content", "")
    return content.strip() if isinstance(content, str) else ""


def extract_order_no_from_text(text: str) -> str | None:
    """从对话文本中提取真实订单号（如 ORDER... / KC...）。"""
    if not text:
        return None
    matches = _ORDER_NO_RE.findall(text)
    if not matches:
        return None
    return matches[-1].upper()


def infer_category_fallback(text: str) -> str:
    """在无法调用大模型时基于关键词确定性推断工单分类。"""
    lowered = text or ""
    if any(kw in lowered for kw in ("投诉", "态度", "举报", "欺骗", "差评", "索赔")):
        return "complaint"
    if any(kw in lowered for kw in ("退货", "退款", "换货", "售后", "维修", "坏了", "破损", "少件")):
        return "after_sale"
    if any(kw in lowered for kw in ("订单", "发货", "物流", "快递", "催单", "拦截")) or extract_order_no_from_text(
        lowered
    ):
        return "order_issue"
    if any(kw in lowered for kw in ("键盘", "轴体", "键帽", "鼠标", "规格", "推荐")):
        return "product_consult"
    return "other"


def _build_deterministic_ticket_fields(
    messages: list[BaseMessage],
    latest_user_message: str,
) -> tuple[str, str, str, str | None]:
    user_lines: list[str] = []
    dialogue_lines: list[str] = []
    for msg in messages[-10:]:
        if isinstance(msg, HumanMessage):
            txt = _extract_text(msg)
            if txt:
                user_lines.append(txt)
                dialogue_lines.append(f"用户：{txt}")
        elif isinstance(msg, AIMessage) and not getattr(msg, "tool_calls", None):
            txt = _extract_text(msg)
            if txt:
                dialogue_lines.append(f"客服：{txt}")

    joined_text = "\n".join(dialogue_lines)
    related_order_no = extract_order_no_from_text(joined_text)
    category = infer_category_fallback(joined_text)

    substantive_user_lines = [
        line for line in user_lines if not _GENERIC_HANDOFF_RE.match(line)
    ]
    focus_text = (
        substantive_user_lines[-1]
        if substantive_user_lines
        else (latest_user_message or (user_lines[-1] if user_lines else "申请人工客服协助"))
    )
    clean_focus = re.sub(r"\s+", " ", focus_text).strip()
    title = clean_focus[:40] if clean_focus and not _GENERIC_HANDOFF_RE.match(clean_focus) else "人工客服咨询协助"
    if related_order_no and related_order_no not in title and len(title) <= 22:
        title = f"{title}（{related_order_no}）"

    summary_lines = [line[:200] for line in dialogue_lines[-6:]]
    summary = "\n".join(summary_lines) if summary_lines else f"用户请求人工客服处理：{clean_focus}"
    return category, title[:128], summary[:1500], related_order_no


class HumanHandoffWorkflow:
    """转人工客服工单创建与衔接工作流。"""

    def __init__(self, *, guest_mode: bool = False) -> None:
        self._guest_mode = guest_mode
        self._extract_model = None

    @property
    def extract_model(self):
        if self._extract_model is None:
            model = init_chat_model(
                model=settings.llm.chat_model,
                model_provider="deepseek",
                api_key=settings.llm.api_key,
                base_url=settings.llm.base_url,
                temperature=0,
            )
            self._extract_model = model.with_structured_output(TicketExtractionResult).with_config(
                {"tags": ["nostream"]}
            )
        return self._extract_model

    async def _summarize_ticket(
        self,
        messages: list[BaseMessage],
        latest_user_message: str,
    ) -> tuple[str, str, str, str | None]:
        fb_cat, fb_title, fb_summary, fb_order_no = _build_deterministic_ticket_fields(
            messages,
            latest_user_message,
        )

        dialogue_lines: list[str] = []
        for msg in messages[-10:]:
            if isinstance(msg, HumanMessage):
                txt = _extract_text(msg)
                if txt:
                    dialogue_lines.append(f"用户：{txt}")
            elif isinstance(msg, AIMessage) and not getattr(msg, "tool_calls", None):
                txt = _extract_text(msg)
                if txt:
                    dialogue_lines.append(f"AI客服：{txt[:400]}")

        conversation_context = "\n".join(dialogue_lines)
        if not conversation_context or not (settings.llm.api_key or "").strip():
            return fb_cat, fb_title, fb_summary, fb_order_no

        try:
            extracted: TicketExtractionResult = await self.extract_model.ainvoke(
                [
                    SystemMessage(content=TICKET_EXTRACT_PROMPT),
                    HumanMessage(content=f"以下是最近对话记录：\n{conversation_context}"),
                ]
            )
            order_no = fb_order_no
            if extracted.related_order_no:
                candidate = extracted.related_order_no.strip().upper()
                if candidate and candidate in conversation_context.upper():
                    order_no = candidate[:64]

            title = (extracted.title or "").strip()[:128] or fb_title
            summary = (extracted.summary or "").strip() or fb_summary
            return extracted.category, title, summary, order_no
        except Exception as exc:
            logger.warning("工单摘要 LLM 提取失败，已回退规则提炼: err=%s", exc)
            return fb_cat, fb_title, fb_summary, fb_order_no

    async def handle(
        self,
        state: CustomerAgentState,
        config: RunnableConfig,
    ) -> dict[str, Any]:
        if self._guest_mode or bool(state.get("is_guest")):
            return {
                "force_ticket": False,
                "turn_cards": [
                    {
                        "card_type": "login_required",
                        "payload": {
                            "redirect_url": "/login",
                            "title": "登录后解锁人工工单与代下单",
                            "message": "当前为访客模式，登录商城账号后即可提交人工工单、使用客服代下单及查询个人订单。",
                            "button_text": "立即登录",
                        },
                    }
                ],
                "messages": [
                    AIMessage(
                        content="当前为访客模式，人工工单需要绑定您的商城账号以便跟踪售后进度。请先登录商城账号后再提交人工工单～"
                    )
                ],
            }

        user_id = _extract_user_id(config) or to_optional_int(state.get("user_id"))
        if user_id is None or user_id <= 0:
            return {
                "turn_cards": [],
                "force_ticket": False,
                "messages": [
                    AIMessage(content="当前登录状态失效，未能为您创建人工工单，请重新登录后重试。")
                ],
            }

        configurable = config.get("configurable") if isinstance(config, dict) else {}
        raw_thread_id = (configurable or {}).get("thread_id")
        session_id: UUID | None = None
        if raw_thread_id:
            try:
                session_id = UUID(str(raw_thread_id))
            except ValueError:
                session_id = None

        messages = list(state.get("messages") or [])
        latest_user_message = ""
        for msg in reversed(messages):
            if isinstance(msg, HumanMessage):
                latest_user_message = _extract_text(msg)
                break

        category, title, summary, related_order_no = await self._summarize_ticket(
            messages,
            latest_user_message,
        )

        async with AsyncSessionFactory() as db_session:
            ticket_service = TicketService(db_session)
            ticket, is_new = await ticket_service.create_or_append_from_handoff(
                user_id=user_id,
                session_id=session_id,
                category=category,
                title=title,
                summary=summary,
                related_order_no=related_order_no,
                user_message=latest_user_message,
            )

        card_payload = {
            "id": str(ticket.id),
            "ticket_no": ticket.ticket_no,
            "category": ticket.category,
            "title": ticket.title,
            "summary": ticket.summary,
            "related_order_no": ticket.related_order_no,
            "status": ticket.status,
            "action_url": "/client/cs/tickets",
            "tab": "tickets",
        }
        order_hint = (
            f"（关联订单：**{ticket.related_order_no}**）"
            if ticket.related_order_no
            else ""
        )
        if is_new:
            reply_text = (
                f"已为您创建人工客服工单（工单号：**{ticket.ticket_no}**）{order_hint}，"
                f"问题摘要已同步至售后专员队列。\n\n"
                "您可点击下方卡片「查看我的工单」跟踪处理进度或继续补充说明。"
            )
        else:
            reply_text = (
                f"已将您的最新补充同步至当前跟进中的工单（工单号：**{ticket.ticket_no}**）{order_hint}，"
                "专员会优先查看。\n\n"
                "您可点击下方卡片「查看我的工单」查看最新回复。"
            )

        return {
            "force_ticket": False,
            "turn_cards": [{"card_type": "ticket_created", "payload": card_payload}],
            "messages": [AIMessage(content=reply_text)],
        }


def init_human_handoff_agent(*, guest_mode: bool = False):
    """构建转人工客服工单节点。"""
    workflow = HumanHandoffWorkflow(guest_mode=guest_mode)

    async def human_handoff_node(
        state: CustomerAgentState,
        config: RunnableConfig,
    ) -> dict[str, Any]:
        return await workflow.handle(state, config)

    return human_handoff_node
