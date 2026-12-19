from __future__ import annotations

import asyncio
from dataclasses import dataclass, field, replace
import re
import time
from typing import Any, Literal

from app.core.config import settings
from app.core.logging import get_logger
from app.infra.database import AsyncSessionFactory
from app.rag.models import ParentChunk
from app.rag.query_transform import QueryPlan, QueryTransformer
from app.rag.repository import ParentChunkRepository
from app.rag.reranker import DashScopeReranker, RerankTraceResult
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


@dataclass(slots=True)
class SubQueryRecallTrace:
    """单个子查询的稠密与稀疏召回明细。"""

    sub_query: str
    dense_query: str
    dense_hits: list[RetrievedSubChunk] = field(default_factory=list)
    sparse_hits: list[RetrievedSubChunk] = field(default_factory=list)


@dataclass(slots=True)
class RrfCandidateTrace:
    """RRF 粗排融合候选追踪明细。"""

    chunk: RetrievedSubChunk
    rrf_score: float
    rrf_rank: int
    dense_rank: int | None = None
    dense_score: float | None = None
    sparse_rank: int | None = None
    sparse_score: float | None = None
    in_rerank_window: bool = False


@dataclass(slots=True)
class RerankStageItemTrace:
    """精排阶段与粗排对比的单条候选追踪项。"""

    chunk: RetrievedSubChunk
    rrf_rank: int
    rrf_score: float
    rerank_rank: int | None = None
    rerank_score: float | None = None
    rank_delta: int | None = None
    passed_threshold: bool = False
    selected_for_parent: bool = False


@dataclass(slots=True)
class RerankStageTrace:
    """精排阶段完整追踪结果。"""

    enabled: bool
    model: str
    rerank_query: str
    input_count: int = 0
    returned_count: int = 0
    filtered_out_count: int = 0
    min_score: float = 0.0
    fallback_used: bool = False
    fallback_reason: str | None = None
    elapsed_ms: float = 0.0
    items: list[RerankStageItemTrace] = field(default_factory=list)


@dataclass(slots=True)
class MatchedChildTrace:
    """最终精排父块对应的命中子块明细。"""

    chunk: RetrievedSubChunk
    score: float
    rrf_rank: int
    rerank_rank: int | None = None


@dataclass(slots=True)
class FinalParentTrace:
    """最终精排（及插图回补）父块追踪项。"""

    rank: int
    parent: ParentChunk
    score: float
    score_source: Literal["rerank", "rrf", "image_backfill"]
    is_image_backfill: bool = False
    matched_children: list[MatchedChildTrace] = field(default_factory=list)


@dataclass(slots=True)
class StageTimingsTrace:
    """各检索调试阶段耗时（毫秒）。"""

    query_transform: float = 0.0
    vector_recall: float = 0.0
    rrf_merge: float = 0.0
    rerank: float = 0.0
    parent_fetch: float = 0.0
    image_backfill: float = 0.0
    answer_generation: float = 0.0
    total: float = 0.0


@dataclass(slots=True)
class RetrievalSummaryTrace:
    """全链路检索统计摘要。"""

    dense_total_hits: int = 0
    sparse_total_hits: int = 0
    rrf_candidate_count: int = 0
    rerank_input_count: int = 0
    rerank_passed_count: int = 0
    rerank_filtered_count: int = 0
    final_parent_count: int = 0
    image_backfill_count: int = 0


@dataclass(slots=True)
class RetrievalDebugTrace:
    """ParentChunkRetriever.retrieve_with_trace 返回的全链路调试追踪结构。"""

    query: str
    effective_categories: list[str] | None
    effective_doc_id: str | None
    effective_product_id: int | None
    effective_top_k: int
    effective_fetch_k: int
    rerank_window_size: int
    effective_rerank_top_n: int
    effective_rerank_min_score: float
    effective_enable_query_rewrite: bool
    effective_enable_hyde: bool
    effective_enable_multi_hop: bool
    effective_enable_rerank: bool
    effective_enable_image_backfill: bool
    query_plan: QueryPlan
    query_plan_fallback_used: bool
    query_plan_elapsed_ms: float
    sub_query_traces: list[SubQueryRecallTrace]
    rrf_candidates: list[RrfCandidateTrace]
    rerank_stage: RerankStageTrace
    stage_timings_ms: StageTimingsTrace
    final_parents: list[FinalParentTrace]
    summary: RetrievalSummaryTrace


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


def _rrf_merge_with_trace(
    sub_query_traces: list[SubQueryRecallTrace],
    *,
    rerank_window_size: int,
    k_rrf: int = 60,
) -> list[RrfCandidateTrace]:
    """执行与 _rrf_merge 一致的 RRF 融合，同时记录每个子块在 Dense/Sparse 的最佳排名与分值。"""
    scores: dict[str, float] = {}
    best_item: dict[str, RetrievedSubChunk] = {}
    best_dense: dict[str, tuple[int, float]] = {}
    best_sparse: dict[str, tuple[int, float]] = {}

    for trace in sub_query_traces:
        for rank, item in enumerate(trace.dense_hits, start=1):
            cid = item.chunk_id
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (k_rrf + rank)
            if cid not in best_item:
                best_item[cid] = item
            prev = best_dense.get(cid)
            if prev is None or rank < prev[0] or (rank == prev[0] and item.score > prev[1]):
                best_dense[cid] = (rank, float(item.score))

        for rank, item in enumerate(trace.sparse_hits, start=1):
            cid = item.chunk_id
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (k_rrf + rank)
            if cid not in best_item:
                best_item[cid] = item
            prev = best_sparse.get(cid)
            if prev is None or rank < prev[0] or (rank == prev[0] and item.score > prev[1]):
                best_sparse[cid] = (rank, float(item.score))

    ordered_ids = sorted(scores.keys(), key=lambda cid: scores[cid], reverse=True)
    candidates: list[RrfCandidateTrace] = []
    for rrf_rank, cid in enumerate(ordered_ids, start=1):
        dense_info = best_dense.get(cid)
        sparse_info = best_sparse.get(cid)
        candidates.append(
            RrfCandidateTrace(
                chunk=best_item[cid],
                rrf_score=scores[cid],
                rrf_rank=rrf_rank,
                dense_rank=dense_info[0] if dense_info is not None else None,
                dense_score=dense_info[1] if dense_info is not None else None,
                sparse_rank=sparse_info[0] if sparse_info is not None else None,
                sparse_score=sparse_info[1] if sparse_info is not None else None,
                in_rerank_window=rrf_rank <= rerank_window_size,
            )
        )
    return candidates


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

    async def retrieve_with_trace(
        self,
        query: str,
        k: int = 4,
        *,
        fetch_k: int | None = None,
        rerank_top_n: int | None = None,
        rerank_min_score: float | None = None,
        product_id: int | None = None,
        categories: list[str] | None = None,
        doc_id: str | None = None,
        conversation_context: str = "",
        enable_query_rewrite: bool | None = None,
        enable_hyde: bool | None = None,
        enable_multi_hop: bool | None = None,
        enable_rerank: bool = True,
        enable_image_backfill: bool = True,
    ) -> RetrievalDebugTrace:
        """执行完整混合检索并返回各阶段结构化调试追踪数据（纯只读，不影响线上 retrieve 行为）。"""
        total_started = time.perf_counter()
        cleaned_query = (query or "").strip()

        resolved_fetch_k = fetch_k if fetch_k is not None else settings.rag.fetch_k
        rerank_window_size = max(resolved_fetch_k * 2, 16)
        resolved_rerank_top_n = rerank_top_n if rerank_top_n is not None else max(k * 2, 6)
        resolved_rerank_min_score = (
            rerank_min_score if rerank_min_score is not None else settings.rag.rerank_min_score
        )
        resolved_enable_rewrite = (
            self._query_transformer.enable_rewrite
            if enable_query_rewrite is None
            else bool(enable_query_rewrite)
        )
        resolved_enable_hyde = (
            self._query_transformer.enable_hyde if enable_hyde is None else bool(enable_hyde)
        )
        resolved_enable_multi_hop = (
            self._query_transformer.enable_multi_hop
            if enable_multi_hop is None
            else bool(enable_multi_hop)
        )
        resolved_enable_rerank = bool(enable_rerank)
        resolved_enable_image_backfill = bool(enable_image_backfill)

        if not cleaned_query or k <= 0:
            empty_plan = QueryPlan(
                rewritten_query=cleaned_query,
                sub_queries=[],
                hyde_document="",
                is_multi_hop=False,
            )
            return RetrievalDebugTrace(
                query=cleaned_query,
                effective_categories=categories,
                effective_doc_id=doc_id,
                effective_product_id=product_id,
                effective_top_k=k,
                effective_fetch_k=resolved_fetch_k,
                rerank_window_size=rerank_window_size,
                effective_rerank_top_n=resolved_rerank_top_n,
                effective_rerank_min_score=resolved_rerank_min_score,
                effective_enable_query_rewrite=resolved_enable_rewrite,
                effective_enable_hyde=resolved_enable_hyde,
                effective_enable_multi_hop=resolved_enable_multi_hop,
                effective_enable_rerank=resolved_enable_rerank,
                effective_enable_image_backfill=resolved_enable_image_backfill,
                query_plan=empty_plan,
                query_plan_fallback_used=False,
                query_plan_elapsed_ms=0.0,
                sub_query_traces=[],
                rrf_candidates=[],
                rerank_stage=RerankStageTrace(
                    enabled=resolved_enable_rerank,
                    model=self._reranker.model,
                    rerank_query=cleaned_query,
                    min_score=resolved_rerank_min_score,
                ),
                stage_timings_ms=StageTimingsTrace(
                    total=round((time.perf_counter() - total_started) * 1000, 1)
                ),
                final_parents=[],
                summary=RetrievalSummaryTrace(),
            )

        # 1. 查询重写 / HyDE / Multi-hop
        qt_started = time.perf_counter()
        plan, qt_fallback = await self._query_transformer.transform_with_overrides(
            cleaned_query,
            conversation_context,
            enable_rewrite=resolved_enable_rewrite,
            enable_hyde=resolved_enable_hyde,
            enable_multi_hop=resolved_enable_multi_hop,
        )
        qt_ms = round((time.perf_counter() - qt_started) * 1000, 1)
        sub_queries = (plan.sub_queries or [plan.rewritten_query or cleaned_query])[:3]

        # 2. 稠密检索 + BM25 稀疏检索并行召回
        vec_started = time.perf_counter()
        dense_queries: list[str] = []
        search_tasks = []
        for sq in sub_queries:
            dense_query = f"{sq}\n{plan.hyde_document}" if plan.hyde_document else sq
            dense_queries.append(dense_query)
            search_tasks.append(
                self._vector_store.adense_search(
                    dense_query,
                    limit=resolved_fetch_k,
                    product_id=product_id,
                    categories=categories,
                    doc_id=doc_id,
                )
            )
            search_tasks.append(
                self._vector_store.asparse_search(
                    sq,
                    limit=resolved_fetch_k,
                    product_id=product_id,
                    categories=categories,
                    doc_id=doc_id,
                )
            )

        raw_search_results = await asyncio.gather(*search_tasks)
        vec_ms = round((time.perf_counter() - vec_started) * 1000, 1)

        sub_query_traces: list[SubQueryRecallTrace] = []
        for idx, sq in enumerate(sub_queries):
            dense_hits = [replace(item, channel="dense") for item in raw_search_results[2 * idx]]
            sparse_hits = [
                replace(item, channel="sparse") for item in raw_search_results[2 * idx + 1]
            ]
            sub_query_traces.append(
                SubQueryRecallTrace(
                    sub_query=sq,
                    dense_query=dense_queries[idx],
                    dense_hits=dense_hits,
                    sparse_hits=sparse_hits,
                )
            )

        dense_total_hits = sum(len(t.dense_hits) for t in sub_query_traces)
        sparse_total_hits = sum(len(t.sparse_hits) for t in sub_query_traces)

        # 3. RRF 粗排融合去重
        rrf_started = time.perf_counter()
        rrf_candidates = _rrf_merge_with_trace(
            sub_query_traces,
            rerank_window_size=rerank_window_size,
        )
        rrf_ms = round((time.perf_counter() - rrf_started) * 1000, 1)
        rrf_by_cid = {cand.chunk.chunk_id: cand for cand in rrf_candidates}

        # 4. Rerank 精排（或跳过直通 RRF）
        rerank_query = plan.rewritten_query or cleaned_query
        rerank_window = [
            replace(cand.chunk, score=cand.rrf_score, channel="hybrid")
            for cand in rrf_candidates[:rerank_window_size]
        ]

        rerank_result: RerankTraceResult | None = None
        rerank_ms = 0.0
        if not rrf_candidates:
            selected_children: list[RetrievedSubChunk] = []
            score_source: Literal["rerank", "rrf"] = "rerank" if resolved_enable_rerank else "rrf"
        elif resolved_enable_rerank:
            rr_started = time.perf_counter()
            rerank_result = await self._reranker.arerank_with_trace(
                rerank_query,
                rerank_window,
                top_n=resolved_rerank_top_n,
                min_score=resolved_rerank_min_score,
            )
            rerank_ms = round((time.perf_counter() - rr_started) * 1000, 1)
            selected_children = rerank_result.passed_chunks
            score_source = "rrf" if rerank_result.fallback_used else "rerank"
        else:
            selected_children = [
                replace(cand.chunk, score=cand.rrf_score, channel="hybrid")
                for cand in rrf_candidates
            ]
            score_source = "rrf"

        # 5. 按顺序提取去重 parent_id 并回查 PostgreSQL 父块
        pf_started = time.perf_counter()
        parent_ids_ordered: list[str] = []
        children_by_parent: dict[str, list[RetrievedSubChunk]] = {}
        for sub_chunk in selected_children:
            pid = sub_chunk.parent_id
            if not pid:
                continue
            if pid not in children_by_parent:
                if len(parent_ids_ordered) >= k:
                    continue
                parent_ids_ordered.append(pid)
                children_by_parent[pid] = []
            children_by_parent[pid].append(sub_chunk)

        parents: list[ParentChunk] = []
        if parent_ids_ordered:
            async with self._session_factory() as session:
                repo = ParentChunkRepository(session)
                parents = await repo.query_by_ids(parent_ids_ordered)
        pf_ms = round((time.perf_counter() - pf_started) * 1000, 1)

        parent_map = {str(parent.id): parent for parent in parents}

        rerank_rank_by_cid: dict[str, int | None] = {}
        if rerank_result is not None and not rerank_result.fallback_used:
            for rr_item in rerank_result.items:
                rerank_rank_by_cid[rr_item.chunk.chunk_id] = rr_item.rerank_rank

        regular_parent_results: list[RetrievedParentResult] = []
        final_parents: list[FinalParentTrace] = []
        selected_chunk_ids: set[str] = set()

        for pid in parent_ids_ordered:
            parent = parent_map.get(pid)
            if parent is None:
                continue
            matched = children_by_parent.get(pid, [])
            top_score = max((c.score for c in matched), default=0.0)
            regular_parent_results.append(
                RetrievedParentResult(
                    parent=parent,
                    score=top_score,
                    matched_children=matched,
                    query_plan=plan,
                )
            )
            matched_traces: list[MatchedChildTrace] = []
            for child in matched:
                selected_chunk_ids.add(child.chunk_id)
                rrf_info = rrf_by_cid.get(child.chunk_id)
                matched_traces.append(
                    MatchedChildTrace(
                        chunk=child,
                        score=float(child.score),
                        rrf_rank=rrf_info.rrf_rank if rrf_info is not None else 0,
                        rerank_rank=rerank_rank_by_cid.get(child.chunk_id),
                    )
                )
            final_parents.append(
                FinalParentTrace(
                    rank=len(final_parents) + 1,
                    parent=parent,
                    score=float(top_score),
                    score_source=score_source,
                    is_image_backfill=False,
                    matched_children=matched_traces,
                )
            )

        # 构建 rerank_stage 追踪明细（包含 selected_for_parent 与 rank_delta）
        if rerank_result is not None:
            rerank_items: list[RerankStageItemTrace] = []
            for rr_item in rerank_result.items:
                rrf_info = rrf_by_cid.get(rr_item.chunk.chunk_id)
                rrf_rank = rrf_info.rrf_rank if rrf_info is not None else rr_item.candidate_index + 1
                rrf_score = rrf_info.rrf_score if rrf_info is not None else float(rr_item.chunk.score)
                rank_delta = (
                    rrf_rank - rr_item.rerank_rank
                    if rr_item.rerank_rank is not None
                    else None
                )
                rerank_items.append(
                    RerankStageItemTrace(
                        chunk=rr_item.chunk,
                        rrf_rank=rrf_rank,
                        rrf_score=rrf_score,
                        rerank_rank=rr_item.rerank_rank,
                        rerank_score=rr_item.rerank_score,
                        rank_delta=rank_delta,
                        passed_threshold=rr_item.passed_threshold,
                        selected_for_parent=rr_item.chunk.chunk_id in selected_chunk_ids,
                    )
                )
            rerank_stage = RerankStageTrace(
                enabled=True,
                model=rerank_result.model,
                rerank_query=rerank_query,
                input_count=rerank_result.input_count,
                returned_count=rerank_result.returned_count,
                filtered_out_count=rerank_result.filtered_out_count,
                min_score=resolved_rerank_min_score,
                fallback_used=rerank_result.fallback_used,
                fallback_reason=rerank_result.fallback_reason,
                elapsed_ms=rerank_ms,
                items=rerank_items,
            )
        else:
            rerank_stage = RerankStageTrace(
                enabled=resolved_enable_rerank,
                model=self._reranker.model,
                rerank_query=rerank_query,
                input_count=0,
                returned_count=0,
                filtered_out_count=0,
                min_score=resolved_rerank_min_score,
                fallback_used=False,
                fallback_reason=None,
                elapsed_ms=0.0,
                items=[],
            )

        # 6. 可选视觉插图父块回补
        image_backfill_count = 0
        ib_ms = 0.0
        if resolved_enable_image_backfill and regular_parent_results:
            ib_started = time.perf_counter()
            extra_parents = await self.find_related_image_parents(
                cleaned_query,
                regular_parent_results,
                max_extra=1,
            )
            ib_ms = round((time.perf_counter() - ib_started) * 1000, 1)
            for extra in extra_parents:
                final_parents.append(
                    FinalParentTrace(
                        rank=len(final_parents) + 1,
                        parent=extra.parent,
                        score=float(extra.score),
                        score_source="image_backfill",
                        is_image_backfill=True,
                        matched_children=[],
                    )
                )
                image_backfill_count += 1

        total_ms = round((time.perf_counter() - total_started) * 1000, 1)
        stage_timings = StageTimingsTrace(
            query_transform=qt_ms,
            vector_recall=vec_ms,
            rrf_merge=rrf_ms,
            rerank=rerank_ms,
            parent_fetch=pf_ms,
            image_backfill=ib_ms,
            answer_generation=0.0,
            total=total_ms,
        )
        summary = RetrievalSummaryTrace(
            dense_total_hits=dense_total_hits,
            sparse_total_hits=sparse_total_hits,
            rrf_candidate_count=len(rrf_candidates),
            rerank_input_count=rerank_stage.input_count,
            rerank_passed_count=rerank_stage.returned_count,
            rerank_filtered_count=rerank_stage.filtered_out_count,
            final_parent_count=len(final_parents),
            image_backfill_count=image_backfill_count,
        )
        return RetrievalDebugTrace(
            query=cleaned_query,
            effective_categories=categories,
            effective_doc_id=doc_id,
            effective_product_id=product_id,
            effective_top_k=k,
            effective_fetch_k=resolved_fetch_k,
            rerank_window_size=rerank_window_size,
            effective_rerank_top_n=resolved_rerank_top_n,
            effective_rerank_min_score=resolved_rerank_min_score,
            effective_enable_query_rewrite=resolved_enable_rewrite,
            effective_enable_hyde=resolved_enable_hyde,
            effective_enable_multi_hop=resolved_enable_multi_hop,
            effective_enable_rerank=resolved_enable_rerank,
            effective_enable_image_backfill=resolved_enable_image_backfill,
            query_plan=plan,
            query_plan_fallback_used=qt_fallback,
            query_plan_elapsed_ms=qt_ms,
            sub_query_traces=sub_query_traces,
            rrf_candidates=rrf_candidates,
            rerank_stage=rerank_stage,
            stage_timings_ms=stage_timings,
            final_parents=final_parents,
            summary=summary,
        )
