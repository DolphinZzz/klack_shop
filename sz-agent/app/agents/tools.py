from __future__ import annotations

import re
from typing import Literal

from langchain.tools import tool

from app.rag import get_retriever

_INTERNAL_ROUTE_RE = re.compile(
    r"/order\\?_payment\?orderNo=[^\s)），。；;\u4e00-\u9fff]*", re.IGNORECASE
)
_LATEX_ARTIFACT_RE = re.compile(
    r"(?:或\s*)?\$\{[^\n$]*\}\s*\d*\s*\)?\s*\$?"
)
_CAN_APPLY_RE = re.compile(
    r"\bcan\\?_apply\\?_after\\?_sale\s*=\s*(?:true|false)\b", re.IGNORECASE
)
_PAID_STATUS_RE = re.compile(
    r"(?:paid\s*=\s*\d+\s*[,，]?\s*)?(?:status\s*=\s*\d+(?:\s*(?:或|/|and|or)\s*(?:status\s*=\s*)?\d+)*)"
    r"|paid\s*=\s*\d+",
    re.IGNORECASE,
)
_TECH_FIELD_RE = re.compile(r"\b(?:now\\?_money|integral|expressNo|orderNo)\b")
_FRONTEND_DISPLAY_RE = re.compile(r"前端展示(?=[待已])")
_EMPTY_PARENS_RE = re.compile(r"[（(]\s*(?:[,，;；、或和\s]*)\s*[）)]")
_LEADING_PARENS_PUNCT_RE = re.compile(r"([（(])\s*(?:[,，;；、]+|(?:或|和)\b)\s*")
_TRAILING_PARENS_PUNCT_RE = re.compile(r"\s*(?:[,，;；、]+|(?:或|和)\s*)\s*([）)])")


def sanitize_customer_clause_text(text: str) -> str:
    """剔除知识库条款中面向开发者的数据库字段、状态枚举和内部路由说明，避免暴露给终端用户。"""
    if not text:
        return ""

    cleaned = _INTERNAL_ROUTE_RE.sub("「订单支付」", text)
    cleaned = _LATEX_ARTIFACT_RE.sub("", cleaned)
    cleaned = _CAN_APPLY_RE.sub("", cleaned)
    cleaned = _PAID_STATUS_RE.sub("", cleaned)
    cleaned = _TECH_FIELD_RE.sub("", cleaned)
    cleaned = _FRONTEND_DISPLAY_RE.sub("", cleaned)

    # 反复清理因移除技术字段产生的空括号及残余标点
    for _ in range(3):
        cleaned = _LEADING_PARENS_PUNCT_RE.sub(r"\1", cleaned)
        cleaned = _TRAILING_PARENS_PUNCT_RE.sub(r"\1", cleaned)
        cleaned = _EMPTY_PARENS_RE.sub("", cleaned)

    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([，。；：、）)])", r"\1", cleaned)
    return cleaned.strip()


@tool
async def retrieve_policy_clause(
    query: str,
    category: Literal["consumer_law", "mall_policy", "faq", "product_guide"] | None = None,
    product_id: int | None = None,
    k: int = 4,
) -> str:
    """检索消费者权益保护法规、七天无理由退货暂行办法及咔嗒造物商城服务规范条款。

    Args:
        query: 需要查询的售后规则、法规或商品条款问题。
        category: 可选知识分类过滤（consumer_law、mall_policy、faq、product_guide）。
        product_id: 可选产品 ID（按产品隔离检索时传入）。
        k: 返回父块条款数量，默认 4。
    """
    retriever = get_retriever()
    categories = [category] if category else None
    results = await retriever.retrieve(
        query,
        k=max(1, min(k, 8)),
        product_id=product_id,
        categories=categories,
    )
    if not results:
        return (
            "未在知识库中检索到与该问题高度匹配的条文或规则。"
            "请勿编造任何法律条文或商城规定，请如实说明未查到明确依据并建议用户转人工客服确认。"
        )

    blocks: list[str] = []
    for idx, item in enumerate(results, start=1):
        parent = item.parent
        section_str = " > ".join(parent.section_path or [])
        child_pages = sorted({c.metadata.get("page", parent.page) for c in item.matched_children})
        pages_str = ", ".join(str(p) for p in child_pages) if child_pages else str(parent.page)
        blocks.append(
            f"【条文依据 {idx}】\n"
            f"文档：《{parent.clause_name}》（{parent.filename}）\n"
            f"章节：{section_str or '-'}\n"
            f"页码：第 {pages_str} 页 | 相关度：{item.score:.4f}\n"
            f"正文：\n{sanitize_customer_clause_text(parent.content)}"
        )
    return "\n\n---\n\n".join(blocks)
