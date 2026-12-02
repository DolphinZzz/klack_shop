from __future__ import annotations

import asyncio
from dataclasses import dataclass, field, replace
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
