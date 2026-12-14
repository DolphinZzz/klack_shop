from __future__ import annotations

import asyncio
from dataclasses import dataclass, field, replace
import re
from typing import Any

from app.core.config import settings
from app.core.logging import get_logger
from app.infra.database import AsyncSessionFactory
from app.rag.models import ParentChunk
from app.rag.query_transform import QueryPlan, QueryTransformer
from app.rag.repository import ParentChunkRepository
from app.rag.reranker import DashScopeReranker
from app.rag.vector_store import HybridMilvusVectorStore, RetrievedSubChunk

logger = get_logger(__name__)

_VISUAL_GUIDE_QUERY_RE = re.compile(
    r"(开关|拨动|拨到|档位|在哪|哪边|哪侧|位置|接口|插口|USB-?C|Type-?C|"
    r"指示灯|外观|俯视图|侧视图|示意图|布局|按键|组合键|接收器仓)",
    re.IGNORECASE,
)
_ALNUM_TOKEN_RE = re.compile(r"[a-zA-Z]+(?:[-+./]?[a-zA-Z0-9]+)*|[0-9]+(?:\.[0-9]+)?[a-zA-Z]+")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
_QUERY_STOP_TERMS = frozenset(
    {
        "怎么",
        "如何",
        "什么",
        "哪里",
        "在哪",
        "哪边",
        "哪侧",
        "哪个",
        "哪些",
        "请问",
        "键盘",
        "产品",
        "外设",
        "模式",
        "使用",
        "操作",
        "方法",
        "说明",
        "功能",
        "一下",
        "这个",
        "这款",
        "可以",
        "需要",
        "问题",
        "意思",
        "图示",
        "图片",
        "位置",
    }
)


def _extract_visual_feature_terms(text: str) -> set[str]:
    """提取用于匹配说明书插图 caption 的通用关键词（英数技术词 + 非停用双字中文词）。"""
    terms: set[str] = set()
    if not text:
        return terms
    for token in _ALNUM_TOKEN_RE.findall(text):
        low = token.lower()
        if len(low) >= 2 and not re.fullmatch(r"v\d+", low):
            terms.add(low)
    for run in _CJK_RUN_RE.findall(text):
        for i in range(len(run) - 1):
            bigram = run[i : i + 2]
            if bigram not in _QUERY_STOP_TERMS:
                terms.add(bigram)
    return terms


def _parent_image_captions_text(parent: ParentChunk) -> str:
    meta = getattr(parent, "metadata_json", None)
    if not isinstance(meta, dict):
        return ""
    raw_images = meta.get("images")
    if not isinstance(raw_images, list):
        return ""
    captions = [
        str(img.get("caption") or "").strip()
        for img in raw_images
        if isinstance(img, dict) and str(img.get("url") or "").strip()
    ]
    return " ".join(c for c in captions if c)


@dataclass(slots=True)
class RetrievedParentResult:
    """检索增强最终返回的父块结果（附带匹配的子块、Metadata 与重排分数）。"""

    parent: ParentChunk
    score: float
    matched_children: list[RetrievedSubChunk] = field(default_factory=list)
    query_plan: QueryPlan | None = None


def _rrf_merge(ranked_lists: list[list[RetrievedSubChunk]], *, k_rrf: int = 60) -> list[RetrievedSubChunk]:
    """对多跳/多路（稠密 + 稀疏）召回结果做 RRF 融合去重。"""
    scores: dict[str, float] = {}
    best_item: dict[str, RetrievedSubChunk] = {}

    for hits in ranked_lists:
        for rank, item in enumerate(hits, start=1):
            cid = item.chunk_id
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (k_rrf + rank)
            if cid not in best_item:
                best_item[cid] = item

    merged = [
        replace(best_item[cid], score=rrf_score, channel="hybrid")
        for cid, rrf_score in scores.items()
    ]
    merged.sort(key=lambda x: x.score, reverse=True)
    return merged


class ParentChunkRetriever:
    """
    在线检索增强核心 Retriever：
    1. 查询重写 / HyDE / Multi-hop
    2. 稠密检索 + BM25 稀疏检索并行召回
    3. Reranker 模型重排
    4. 召回子块 (sub_chunk)
    5. 按 parent_id 回查 PostgreSQL 父块并按精排顺序返回
    """

    def __init__(
        self,
        vector_store: HybridMilvusVectorStore,
        *,
        query_transformer: QueryTransformer | None = None,
        reranker: DashScopeReranker | None = None,
        session_factory: Any | None = None,
    ) -> None:
        self._vector_store = vector_store
        self._query_transformer = query_transformer or QueryTransformer()
        self._reranker = reranker or DashScopeReranker()
        self._session_factory = session_factory or AsyncSessionFactory

    async def retrieve(
        self,
        query: str,
        k: int = 4,
        *,
        product_id: int | None = None,
        categories: list[str] | None = None,
        doc_id: str | None = None,
        conversation_context: str = "",
    ) -> list[RetrievedParentResult]:
        if not query or not query.strip() or k <= 0:
            return []

        # 1. 查询重写 / HyDE / Multi-hop
        plan = await self._query_transformer.transform(query, conversation_context)
        sub_queries = plan.sub_queries or [plan.rewritten_query or query.strip()]
        fetch_k = max(settings.rag.fetch_k, k * 3)

        # 2. 稠密检索 + BM25 稀疏检索并行召回
        search_tasks = []
        for sq in sub_queries[:3]:
            dense_query = f"{sq}\n{plan.hyde_document}" if plan.hyde_document else sq
            search_tasks.append(
                self._vector_store.adense_search(
                    dense_query,
                    limit=fetch_k,
                    product_id=product_id,
                    categories=categories,
                    doc_id=doc_id,
                )
            )
            search_tasks.append(
                self._vector_store.asparse_search(
                    sq,
                    limit=fetch_k,
                    product_id=product_id,
                    categories=categories,
                    doc_id=doc_id,
                )
            )

        ranked_lists = await asyncio.gather(*search_tasks)
        candidates = _rrf_merge(list(ranked_lists))
        if not candidates:
            return []

        # 3. Reranker 模型重排（截取合理候选窗口送入跨编码模型）
        rerank_window = candidates[: max(fetch_k * 2, 16)]
        rerank_query = plan.rewritten_query or query.strip()
        reranked_children = await self._reranker.arerank(
            rerank_query,
            rerank_window,
            top_n=max(k * 2, 6),
            min_score=settings.rag.rerank_min_score,
        )
        if not reranked_children:
            return []

        # 4. 召回子块并按顺序提取去重 parent_id
        parent_ids_ordered: list[str] = []
        children_by_parent: dict[str, list[RetrievedSubChunk]] = {}
        for sub_chunk in reranked_children:
            pid = sub_chunk.parent_id
            if not pid:
                continue
            if pid not in children_by_parent:
                if len(parent_ids_ordered) >= k:
                    continue
                parent_ids_ordered.append(pid)
                children_by_parent[pid] = []
            children_by_parent[pid].append(sub_chunk)

        if not parent_ids_ordered:
            return []

        # 5. 按 parent_id 回查 PostgreSQL 父块
        async with self._session_factory() as session:
            repo = ParentChunkRepository(session)
            parents = await repo.query_by_ids(parent_ids_ordered)

        parent_map = {str(parent.id): parent for parent in parents}
        results: list[RetrievedParentResult] = []
        for pid in parent_ids_ordered:
            parent = parent_map.get(pid)
            if parent is None:
                continue
            matched = children_by_parent.get(pid, [])
            top_score = max((c.score for c in matched), default=0.0)
            results.append(
                RetrievedParentResult(
                    parent=parent,
                    score=top_score,
                    matched_children=matched,
                    query_plan=plan,
                )
            )
        return results

    async def find_related_image_parents(
        self,
        query: str,
        existing_results: list[RetrievedParentResult],
        *,
        max_extra: int = 1,
    ) -> list[RetrievedParentResult]:
        """当物理位置/开关/接口/按键类问题命中的父块缺少关联插图时，从同文档回补最匹配的带图父块。"""
        if not query or not existing_results or max_extra <= 0:
            return []
        if not _VISUAL_GUIDE_QUERY_RE.search(query):
            return []

        query_terms = _extract_visual_feature_terms(query)
        if not query_terms:
            return []

        # 若已检索到的父块中已包含与当前查询匹配的插图，则无需额外回补
        for item in existing_results:
            cap_text = _parent_image_captions_text(item.parent)
            if not cap_text:
                continue
            cap_low = cap_text.lower()
            if any(term in cap_low for term in query_terms):
                return []

        seen_parent_ids = {str(item.parent.id) for item in existing_results if getattr(item.parent, "id", None)}
        doc_ids = []
        for item in existing_results:
            did = getattr(item.parent, "doc_id", None)
            if did is not None and did not in doc_ids:
                doc_ids.append(did)
            if len(doc_ids) >= 2:
                break
        if not doc_ids:
            return []

        candidates: list[ParentChunk] = []
        async with self._session_factory() as session:
            repo = ParentChunkRepository(session)
            for did in doc_ids:
                parents, _ = await repo.list_by_doc(did, limit=50)
                candidates.extend(parents)

        scored: list[tuple[int, int, ParentChunk]] = []
        for cand in candidates:
            if str(cand.id) in seen_parent_ids:
                continue
            cap_text = _parent_image_captions_text(cand)
            if not cap_text:
                continue
            cap_low = cap_text.lower()
            caption_hits = sum(1 for term in query_terms if term in cap_low)
            if caption_hits <= 0:
                continue
            body_low = f"{' '.join(cand.section_path or [])} {cand.content or ''}".lower()
            body_hits = sum(1 for term in query_terms if term in body_low)
            scored.append((caption_hits, body_hits, cand))

        if not scored:
            return []

        scored.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
        base_score = min((item.score for item in existing_results), default=0.5)
        return [
            RetrievedParentResult(
                parent=cand,
                score=round(base_score * 0.9, 4),
                matched_children=[],
                query_plan=None,
            )
            for _, _, cand in scored[:max_extra]
        ]
