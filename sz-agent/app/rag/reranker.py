from __future__ import annotations

from dataclasses import dataclass, field, replace
import time

import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.rag.vector_store import RetrievedSubChunk

logger = get_logger(__name__)


@dataclass(slots=True)
class RerankTraceItem:
    """Reranker 阶段单条候选打分与阈值判定追踪项。"""

    chunk: RetrievedSubChunk
    candidate_index: int
    rerank_rank: int | None = None
    rerank_score: float | None = None
    passed_threshold: bool = False


@dataclass(slots=True)
class RerankTraceResult:
    """DashScopeReranker.arerank_with_trace 的完整结构化追踪结果。"""

    passed_chunks: list[RetrievedSubChunk] = field(default_factory=list)
    items: list[RerankTraceItem] = field(default_factory=list)
    model: str = ""
    min_score: float = 0.0
    input_count: int = 0
    returned_count: int = 0
    filtered_out_count: int = 0
    fallback_used: bool = False
    fallback_reason: str | None = None
    elapsed_ms: float = 0.0


def _sanitize_rerank_exception(exc: Exception) -> str:
    """将 Reranker 异常映射为脱敏中文原因，严禁泄露密钥、Authorization 头或堆栈。"""
    if isinstance(exc, httpx.TimeoutException):
        return "Reranker 请求超时，已降级为 RRF 排序"
    if isinstance(exc, httpx.HTTPStatusError):
        status_code = exc.response.status_code if exc.response is not None else 0
        if status_code in (401, 403):
            return f"Reranker 鉴权失败 (HTTP {status_code})，已降级为 RRF 排序"
        if status_code > 0:
            return f"Reranker 上游返回异常状态码 (HTTP {status_code})，已降级为 RRF 排序"
        return "Reranker 上游返回异常响应，已降级为 RRF 排序"
    if isinstance(exc, httpx.RequestError):
        return "Reranker 网络连接异常，已降级为 RRF 排序"
    return "Reranker 调用异常，已降级为 RRF 排序"


class DashScopeReranker:
    """基于阿里云 DashScope gte-rerank-v2 的跨编码重排器（异常时自动回退 RRF 分数排序）。"""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        url: str | None = None,
        timeout: float = 15.0,
    ) -> None:
        self.api_key = (api_key if api_key is not None else settings.rag.dashscope_api_key).strip()
        self.model = model or settings.rag.rerank_model
        self.url = url or settings.rag.rerank_url
        self.timeout = timeout

    def _build_fallback_trace(
        self,
        candidates: list[RetrievedSubChunk],
        *,
        top_n: int,
        min_score: float,
        reason: str,
        elapsed_ms: float,
    ) -> RerankTraceResult:
        fallback_chunks = sorted(candidates, key=lambda item: item.score, reverse=True)[:top_n]
        items = [
            RerankTraceItem(
                chunk=cand,
                candidate_index=idx,
                rerank_rank=None,
                rerank_score=None,
                passed_threshold=False,
            )
            for idx, cand in enumerate(candidates)
        ]
        return RerankTraceResult(
            passed_chunks=fallback_chunks,
            items=items,
            model=self.model,
            min_score=min_score,
            input_count=len(candidates),
            returned_count=0,
            filtered_out_count=0,
            fallback_used=True,
            fallback_reason=reason,
            elapsed_ms=elapsed_ms,
        )

    async def arerank_with_trace(
        self,
        query: str,
        candidates: list[RetrievedSubChunk],
        *,
        top_n: int,
        min_score: float = 0.0,
    ) -> RerankTraceResult:
        """执行重排并返回完整追踪结果（保留低于 min_score 的过滤项、未返回项与脱敏降级原因）。"""
        started = time.perf_counter()
        if not candidates or top_n <= 0:
            return RerankTraceResult(
                passed_chunks=[],
                items=[],
                model=self.model,
                min_score=min_score,
                input_count=len(candidates),
                returned_count=0,
                filtered_out_count=0,
                fallback_used=False,
                fallback_reason=None,
                elapsed_ms=0.0,
            )

        if not self.api_key:
            elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
            return self._build_fallback_trace(
                candidates,
                top_n=top_n,
                min_score=min_score,
                reason="未配置 DASHSCOPE_API_KEY，已降级为 RRF 排序",
                elapsed_ms=elapsed_ms,
            )

        payload = {
            "model": self.model,
            "input": {
                "query": query,
                "documents": [item.text for item in candidates],
            },
            "parameters": {
                "return_documents": False,
                "top_n": min(top_n, len(candidates)),
            },
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(self.url, json=payload, headers=headers)
                resp.raise_for_status()
                data = resp.json()

            results = data.get("output", {}).get("results", [])
            if not isinstance(results, list) or not results:
                elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
                return self._build_fallback_trace(
                    candidates,
                    top_n=top_n,
                    min_score=min_score,
                    reason="Reranker 返回结果为空，已降级为 RRF 排序",
                    elapsed_ms=elapsed_ms,
                )

            scored_by_idx: dict[int, float] = {}
            for entry in results:
                if not isinstance(entry, dict):
                    continue
                idx = entry.get("index")
                if not isinstance(idx, int) or idx < 0 or idx >= len(candidates):
                    continue
                relevance = float(entry.get("relevance_score", 0.0))
                if idx not in scored_by_idx or relevance > scored_by_idx[idx]:
                    scored_by_idx[idx] = relevance

            if not scored_by_idx:
                elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
                return self._build_fallback_trace(
                    candidates,
                    top_n=top_n,
                    min_score=min_score,
                    reason="Reranker 返回结果无效，已降级为 RRF 排序",
                    elapsed_ms=elapsed_ms,
                )

            ordered_scored = sorted(
                scored_by_idx.items(),
                key=lambda pair: pair[1],
                reverse=True,
            )[:top_n]

            passed_chunks: list[RetrievedSubChunk] = []
            trace_items: list[RerankTraceItem] = []
            seen_indices: set[int] = set()
            filtered_out_count = 0

            for rerank_rank, (idx, relevance) in enumerate(ordered_scored, start=1):
                seen_indices.add(idx)
                passed = relevance >= min_score
                trace_items.append(
                    RerankTraceItem(
                        chunk=candidates[idx],
                        candidate_index=idx,
                        rerank_rank=rerank_rank,
                        rerank_score=relevance,
                        passed_threshold=passed,
                    )
                )
                if passed:
                    passed_chunks.append(replace(candidates[idx], score=relevance))
                else:
                    filtered_out_count += 1

            for idx, cand in enumerate(candidates):
                if idx in seen_indices:
                    continue
                trace_items.append(
                    RerankTraceItem(
                        chunk=cand,
                        candidate_index=idx,
                        rerank_rank=None,
                        rerank_score=None,
                        passed_threshold=False,
                    )
                )

            elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
            return RerankTraceResult(
                passed_chunks=passed_chunks,
                items=trace_items,
                model=self.model,
                min_score=min_score,
                input_count=len(candidates),
                returned_count=len(passed_chunks),
                filtered_out_count=filtered_out_count,
                fallback_used=False,
                fallback_reason=None,
                elapsed_ms=elapsed_ms,
            )
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
            reason = _sanitize_rerank_exception(exc)
            logger.warning("DashScope Reranker 调用失败，回退为 RRF 融合排序: %s", type(exc).__name__)
            return self._build_fallback_trace(
                candidates,
                top_n=top_n,
                min_score=min_score,
                reason=reason,
                elapsed_ms=elapsed_ms,
            )

    async def arerank(
        self,
        query: str,
        candidates: list[RetrievedSubChunk],
        *,
        top_n: int,
        min_score: float = 0.0,
    ) -> list[RetrievedSubChunk]:
        trace = await self.arerank_with_trace(
            query,
            candidates,
            top_n=top_n,
            min_score=min_score,
        )
        return trace.passed_chunks
