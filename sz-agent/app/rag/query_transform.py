from __future__ import annotations

from typing import Any

from langchain.chat_models import init_chat_model
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

QUERY_TRANSFORM_SYSTEM_PROMPT = """
你是智能客服售后与法规知识库检索查询优化器。请根据用户问题与上下文，输出用于混合检索的查询规划：
1. rewritten_query：消除口语化与指代歧义，改写为精准、规范的条款/规则检索句（保留关键主体、期限、商品类型与行为条件）。
2. sub_queries：如果问题包含多个独立子问题或需要多跳推理（例如同时询问“退货条件”和“运费承担”或“退款时效”），拆分为 2 到 3 个独立子查询并设置 is_multi_hop=true；若为单一明确问题，只输出 1 个子查询并设置 is_multi_hop=false。
3. hyde_document：生成一段 80~160 字的假设性法规或商城服务规范条款摘录（贴近真实法条/服务规范表述），用于提升稠密向量语义召回效果。
""".strip()


class QueryPlan(BaseModel):
    """查询重写 / HyDE / Multi-hop 结构化输出。"""

    rewritten_query: str = Field(description="改写后的规范条款检索主查询")
    sub_queries: list[str] = Field(
        default_factory=list,
        description="拆解后的子查询列表（单问 1 条，多跳问 2-3 条）",
    )
    hyde_document: str = Field(
        default="",
        description="用于稠密检索的假设性条款摘录",
    )
    is_multi_hop: bool = Field(default=False, description="是否需要多跳拆分检索")


class QueryTransformer:
    """在线检索第 1 步：查询重写 + HyDE + Multi-hop（绑定 nostream 标签）。"""

    def __init__(
        self,
        *,
        model: Any | None = None,
        enable_rewrite: bool | None = None,
        enable_hyde: bool | None = None,
        enable_multi_hop: bool | None = None,
    ) -> None:
        self._model = model
        self.enable_rewrite = (
            settings.rag.enable_query_rewrite if enable_rewrite is None else enable_rewrite
        )
        self.enable_hyde = settings.rag.enable_hyde if enable_hyde is None else enable_hyde
        self.enable_multi_hop = (
            settings.rag.enable_multi_hop if enable_multi_hop is None else enable_multi_hop
        )

    def _get_model(self) -> Any | None:
        if self._model is not None:
            return self._model
        if not settings.llm.api_key:
            return None
        base_model = init_chat_model(
            model=settings.llm.chat_model,
            model_provider="deepseek",
            api_key=settings.llm.api_key,
            base_url=settings.llm.base_url,
            temperature=0,
        )
        self._model = base_model.with_structured_output(QueryPlan).with_config(
            {"tags": ["nostream"]}
        )
        return self._model

    async def transform_with_overrides(
        self,
        query: str,
        conversation_context: str = "",
        *,
        enable_rewrite: bool | None = None,
        enable_hyde: bool | None = None,
        enable_multi_hop: bool | None = None,
    ) -> tuple[QueryPlan, bool]:
        """支持单次调试参数覆写的查询规划方法，返回 (QueryPlan, fallback_used)。"""
        cleaned = (query or "").strip()
        if not cleaned:
            return (
                QueryPlan(rewritten_query="", sub_queries=[], hyde_document="", is_multi_hop=False),
                False,
            )

        eff_rewrite = self.enable_rewrite if enable_rewrite is None else bool(enable_rewrite)
        eff_hyde = self.enable_hyde if enable_hyde is None else bool(enable_hyde)
        eff_multi_hop = self.enable_multi_hop if enable_multi_hop is None else bool(enable_multi_hop)

        if not (eff_rewrite or eff_hyde or eff_multi_hop):
            return (
                QueryPlan(
                    rewritten_query=cleaned,
                    sub_queries=[cleaned],
                    hyde_document="",
                    is_multi_hop=False,
                ),
                False,
            )

        model = self._get_model()
        if model is None:
            return (
                QueryPlan(
                    rewritten_query=cleaned,
                    sub_queries=[cleaned],
                    hyde_document="",
                    is_multi_hop=False,
                ),
                True,
            )

        try:
            prompt_user = f"用户问题：{cleaned}"
            if conversation_context.strip():
                prompt_user += f"\n历史上下文：{conversation_context.strip()}"

            plan: QueryPlan = await model.ainvoke(
                [
                    SystemMessage(content=QUERY_TRANSFORM_SYSTEM_PROMPT),
                    HumanMessage(content=prompt_user),
                ]
            )
            rewritten = (plan.rewritten_query or cleaned).strip() if eff_rewrite else cleaned
            if eff_multi_hop:
                sub_queries = [q.strip() for q in plan.sub_queries if q and q.strip()][:3]
                if not sub_queries:
                    sub_queries = [rewritten]
                is_multi = bool(plan.is_multi_hop) and len(sub_queries) > 1
            else:
                sub_queries = [rewritten]
                is_multi = False

            hyde_doc = (plan.hyde_document or "").strip() if eff_hyde else ""
            return (
                QueryPlan(
                    rewritten_query=rewritten,
                    sub_queries=sub_queries,
                    hyde_document=hyde_doc,
                    is_multi_hop=is_multi,
                ),
                False,
            )
        except Exception as exc:
            logger.warning(
                "查询增强 (Rewrite/HyDE/Multi-hop) 失败，回退原始查询: %s",
                type(exc).__name__,
            )
            return (
                QueryPlan(
                    rewritten_query=cleaned,
                    sub_queries=[cleaned],
                    hyde_document="",
                    is_multi_hop=False,
                ),
                True,
            )

    async def transform(self, query: str, conversation_context: str = "") -> QueryPlan:
        plan, _ = await self.transform_with_overrides(query, conversation_context)
        return plan
