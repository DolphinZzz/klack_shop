from __future__ import annotations

from dataclasses import replace
import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.rag.vector_store import RetrievedSubChunk

logger = get_logger(__name__)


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

    async def arerank(
        self,
        query: str,
        candidates: list[RetrievedSubChunk],
        *,
        top_n: int,
        min_score: float = 0.0,
    ) -> list[RetrievedSubChunk]:
        if not candidates or top_n <= 0:
            return []
        if not self.api_key:
            return sorted(candidates, key=lambda item: item.score, reverse=True)[:top_n]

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
                return sorted(candidates, key=lambda item: item.score, reverse=True)[:top_n]

            reranked: list[RetrievedSubChunk] = []
            for entry in results:
                idx = entry.get("index")
                if not isinstance(idx, int) or idx < 0 or idx >= len(candidates):
                    continue
                relevance = float(entry.get("relevance_score", 0.0))
                if relevance < min_score:
                    continue
                reranked.append(replace(candidates[idx], score=relevance))

            reranked.sort(key=lambda item: item.score, reverse=True)
            return reranked[:top_n]
        except Exception as exc:
            logger.warning("DashScope Reranker 调用失败，回退为 RRF 融合排序: %s", exc)
            return sorted(candidates, key=lambda item: item.score, reverse=True)[:top_n]
