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


@tool
async def retrieve_product_guide(query: str, k: int = 4) -> str:
    """检索键盘/外设产品说明书，解答系统兼容性、连接模式、模式开关、组合键、灯效、电量、按键/指示灯及驱动等使用问题。

    Args:
        query: 用户询问的产品使用、系统兼容、设置、组合键、开关或指示灯问题。
        k: 返回说明书父块数量，默认 4（上限 6）。
    """
    retriever = get_retriever()
    results = await retriever.retrieve(
        query,
        k=max(1, min(k, 6)),
        categories=["product_guide"],
    )
    if not results:
        return (
            "未在产品说明书中检索到相关内容。"
            "请勿编造按键组合、参数或操作步骤，请如实告知用户并建议转人工客服确认。"
        )

    find_related = getattr(retriever, "find_related_image_parents", None)
    if callable(find_related):
        extra = await find_related(query, results, max_extra=1)
        if extra:
            results = [*results, *extra]

    blocks: list[str] = []
    for idx, item in enumerate(results, start=1):
        parent = item.parent
        section_str = " > ".join(parent.section_path or [])
        block = (
            f"【说明书依据 {idx}】\n"
            f"文档：《{parent.clause_name}》\n"
            f"章节：{section_str or '-'}\n"
            f"正文：\n{parent.content}"
        )
        metadata = getattr(parent, "metadata_json", None) or {}
        raw_images = metadata.get("images") if isinstance(metadata, dict) else None
        image_lines: list[str] = []
        if isinstance(raw_images, list):
            for img in raw_images:
                if not isinstance(img, dict):
                    continue
                url = str(img.get("url") or "").strip().replace("\n", "")
                if not url:
                    continue
                caption = (
                    str(img.get("caption") or "说明书插图")
                    .strip()
                    .replace("\n", " ")
                    .replace("]", "\\]")
                )
                image_lines.append(f"![{caption}]({url})")
        if image_lines:
            block += "\n可附图片（如需附图请原样复制整行）：\n" + "\n".join(image_lines)
        blocks.append(block)
    return "\n\n---\n\n".join(blocks)
