from __future__ import annotations

import asyncio
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
import pytest
from langchain_core.documents import Document
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.rag.models  # noqa: F401
from app.common.models import Base
from app.core.config import settings
from app.main import app as fastapi_app
from app.modules.kb_admin.schemas import KbSearchDebugRequest
from app.rag.models import KbDocument, ParentChunk
from app.rag.query_transform import QueryPlan, QueryTransformer
from app.rag.reranker import DashScopeReranker
from app.rag.retriever import ParentChunkRetriever
from app.rag.vector_store import RetrievedSubChunk


class _DeterministicHybridVectorStore:
    """可控双路检索测试桩：支持按 dense/sparse 返回不同排序并记录过滤参数。"""

    def __init__(
        self,
        *,
        dense_chunks: list[RetrievedSubChunk],
        sparse_chunks: list[RetrievedSubChunk],
    ) -> None:
        self._dense_chunks = dense_chunks
        self._sparse_chunks = sparse_chunks
        self.calls: list[dict] = []

    def _filter(
        self,
        items: list[RetrievedSubChunk],
        *,
        limit: int,
        product_id: int | None,
        categories: list[str] | None,
        doc_id: str | None,
    ) -> list[RetrievedSubChunk]:
        out: list[RetrievedSubChunk] = []
        for item in items:
            if product_id is not None and item.product_id != product_id:
                continue
            if categories and item.category not in categories:
                continue
            if doc_id and str(item.doc_id) != str(doc_id):
                continue
            out.append(item)
            if len(out) >= limit:
                break
        return out

    async def adense_search(
        self,
        query: str,
        *,
        limit: int = 12,
        product_id: int | None = None,
        categories: list[str] | None = None,
        doc_id: str | None = None,
    ) -> list[RetrievedSubChunk]:
        self.calls.append(
            {
                "channel": "dense",
                "query": query,
                "limit": limit,
                "product_id": product_id,
                "categories": categories,
                "doc_id": doc_id,
            }
        )
        return self._filter(
            self._dense_chunks,
            limit=limit,
            product_id=product_id,
            categories=categories,
            doc_id=doc_id,
        )

    async def asparse_search(
        self,
        query: str,
        *,
        limit: int = 12,
        product_id: int | None = None,
        categories: list[str] | None = None,
        doc_id: str | None = None,
    ) -> list[RetrievedSubChunk]:
        self.calls.append(
            {
                "channel": "sparse",
                "query": query,
                "limit": limit,
                "product_id": product_id,
                "categories": categories,
                "doc_id": doc_id,
            }
        )
        return self._filter(
            self._sparse_chunks,
            limit=limit,
            product_id=product_id,
            categories=categories,
            doc_id=doc_id,
        )


def _make_sub_chunk(
    chunk_id: str,
    parent_id: str,
    doc_id: str,
    *,
    score: float,
    text: str,
    category: str = "product_guide",
    clause_name: str = "VGN S99 说明书",
    section_path: list[str] | None = None,
    page: int = 1,
    chunk_index: int = 0,
    product_id: int | None = 12,
    channel: str = "dense",
) -> RetrievedSubChunk:
    return RetrievedSubChunk(
        chunk_id=chunk_id,
        parent_id=parent_id,
        doc_id=doc_id,
        product_id=product_id,
        clause_name=clause_name,
        category=category,
        section_path=section_path or [clause_name, "05 灯效调节"],
        text=text,
        metadata={
            "source": "knowledge_docs/vgn_s99.pdf",
            "filename": "vgn_s99.pdf",
            "page": page,
            "chunk_id": chunk_id,
            "chunk_index": chunk_index,
            "total_chunks": 6,
            "chunk_size": len(text),
        },
        score=score,
        channel=channel,
    )


async def _setup_test_db(tmp_path):
    db_file = tmp_path / "kb_search_debug.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    doc_id = uuid4()
    other_doc_id = uuid4()
    p1_id = uuid4()
    p2_id = uuid4()
    p3_id = uuid4()
    p_img_id = uuid4()

    async with session_factory() as session:
        async with session.begin():
            session.add_all(
                [
                    KbDocument(
                        id=doc_id,
                        title="VGN S99 说明书",
                        category="product_guide",
                        file_name="vgn_s99.pdf",
                        status="INDEXED",
                        chunk_count=4,
                    ),
                    KbDocument(
                        id=other_doc_id,
                        title="商城服务规范",
                        category="mall_policy",
                        file_name="policy.pdf",
                        status="INDEXED",
                        chunk_count=1,
                    ),
                ]
            )
            await session.flush()
            session.add_all(
                [
                    ParentChunk(
                        id=p1_id,
                        doc_id=doc_id,
                        product_id=12,
                        clause_name="VGN S99 说明书",
                        category="product_guide",
                        section_path=["VGN S99 说明书", "05 灯效调节"],
                        content="Fn+\\| 切换 16 种按键背光 RGB 灯效模式，Fn+方向键调节亮度。",
                        source="knowledge_docs/vgn_s99.pdf",
                        filename="vgn_s99.pdf",
                        page=1,
                        chunk_id=str(p1_id),
                        chunk_index=0,
                        total_chunks=4,
                        chunk_size=34,
                        metadata_json={
                            "images": [
                                {
                                    "url": "https://cdn.example.com/kb-assets/s99/rgb.png",
                                    "caption": "灯效按键示意图",
                                },
                                {
                                    "url": "javascript:alert(1)",
                                    "caption": "非法脚本链接",
                                },
                                {
                                    "url": "/relative/path.png",
                                    "caption": "相对路径应过滤",
                                },
                            ]
                        },
                    ),
                    ParentChunk(
                        id=p2_id,
                        doc_id=doc_id,
                        product_id=12,
                        clause_name="VGN S99 说明书",
                        category="product_guide",
                        section_path=["VGN S99 说明书", "02 三模连接"],
                        content="支持蓝牙、2.4G 与有线三模连接，顶部模式开关可切换档位。",
                        source="knowledge_docs/vgn_s99.pdf",
                        filename="vgn_s99.pdf",
                        page=2,
                        chunk_id=str(p2_id),
                        chunk_index=1,
                        total_chunks=4,
                        chunk_size=30,
                        metadata_json={},
                    ),
                    ParentChunk(
                        id=p_img_id,
                        doc_id=doc_id,
                        product_id=12,
                        clause_name="VGN S99 说明书",
                        category="product_guide",
                        section_path=["VGN S99 说明书", "01 顶部接口与开关示意图"],
                        content="顶部左侧依次为模式拨动开关、Type-C 有线接口和 2.4G 接收器仓。",
                        source="knowledge_docs/vgn_s99.pdf",
                        filename="vgn_s99.pdf",
                        page=1,
                        chunk_id=str(p_img_id),
                        chunk_index=2,
                        total_chunks=4,
                        chunk_size=33,
                        metadata_json={
                            "images": [
                                {
                                    "url": "http://cdn.example.com/kb-assets/s99/switch.png",
                                    "caption": "顶部有线开关与拨动档位示意图",
                                }
                            ]
                        },
                    ),
                    ParentChunk(
                        id=p3_id,
                        doc_id=other_doc_id,
                        product_id=None,
                        clause_name="商城服务规范",
                        category="mall_policy",
                        section_path=["商城服务规范", "退货说明"],
                        content="七天无理由退货规则说明。",
                        source="knowledge_docs/policy.pdf",
                        filename="policy.pdf",
                        page=1,
                        chunk_id=str(p3_id),
                        chunk_index=0,
                        total_chunks=1,
                        chunk_size=12,
                        metadata_json={},
                    ),
                ]
            )

    return engine, session_factory, {
        "doc_id": doc_id,
        "other_doc_id": other_doc_id,
        "p1_id": p1_id,
        "p2_id": p2_id,
        "p3_id": p3_id,
        "p_img_id": p_img_id,
    }


def test_search_debug_request_validation_and_normalization():
    uid = uuid4()
    req = KbSearchDebugRequest(
        query="  VGN s99 灯效  ",
        categories=["product_guide", "faq", "product_guide"],
        doc_id=f"  {uid}  ",
        product_id=12,
        top_k=6,
        fetch_k=20,
        rerank_top_n=10,
        rerank_min_score=0.25,
    )
    assert req.query == "VGN s99 灯效"
    assert req.categories == ["product_guide", "faq"]
    assert req.doc_id == str(uid)

    empty_opt = KbSearchDebugRequest(query="测试", categories=[], doc_id="   ")
    assert empty_opt.categories is None
    assert empty_opt.doc_id is None

    with pytest.raises(ValueError):
        KbSearchDebugRequest(query="   ")
    with pytest.raises(ValueError):
        KbSearchDebugRequest(query="a" * 501)
    with pytest.raises(ValueError):
        KbSearchDebugRequest(query="测试", categories=["unknown_cat"])
    with pytest.raises(ValueError):
        KbSearchDebugRequest(query="测试", doc_id="not-a-uuid")
    with pytest.raises(ValueError):
        KbSearchDebugRequest(query="测试", product_id=0)
    with pytest.raises(ValueError):
        KbSearchDebugRequest(query="测试", top_k=21)
    with pytest.raises(ValueError):
        KbSearchDebugRequest(query="测试", fetch_k=51)
    with pytest.raises(ValueError):
        KbSearchDebugRequest(query="测试", rerank_min_score=1.2)


@pytest.mark.asyncio
async def test_query_transformer_overrides_fallback_and_regression():
    fake_model = SimpleNamespace(
        ainvoke=AsyncMock(
            return_value=QueryPlan(
                rewritten_query="VGN S99 背光灯效与开关位置",
                sub_queries=["VGN S99 背光灯效", "VGN S99 开关位置", "额外3", "应被截断4"],
                hyde_document="本节说明 VGN S99 背光灯效切换方法。",
                is_multi_hop=True,
            )
        )
    )
    qt = QueryTransformer(
        model=fake_model,
        enable_rewrite=True,
        enable_hyde=True,
        enable_multi_hop=True,
    )

    # 1. 全开且截断最多 3 个子查询
    plan, fb = await qt.transform_with_overrides("S99灯效怎么调？")
    assert fb is False
    assert plan.rewritten_query == "VGN S99 背光灯效与开关位置"
    assert len(plan.sub_queries) == 3
    assert plan.is_multi_hop is True
    assert "VGN S99" in plan.hyde_document

    # 2. 关闭 rewrite & hyde & multi_hop 覆写（不调用 LLM 且非降级）
    fake_model.ainvoke.reset_mock()
    plan_off, fb_off = await qt.transform_with_overrides(
        "原始问题",
        enable_rewrite=False,
        enable_hyde=False,
        enable_multi_hop=False,
    )
    assert fb_off is False
    assert plan_off.rewritten_query == "原始问题"
    assert plan_off.sub_queries == ["原始问题"]
    assert plan_off.hyde_document == ""
    assert plan_off.is_multi_hop is False
    fake_model.ainvoke.assert_not_awaited()

    # 3. 单独关闭 rewrite 与 multi_hop，保留 hyde
    plan_partial, fb_partial = await qt.transform_with_overrides(
        "原始问题",
        enable_rewrite=False,
        enable_hyde=True,
        enable_multi_hop=False,
    )
    assert fb_partial is False
    assert plan_partial.rewritten_query == "原始问题"
    assert plan_partial.sub_queries == ["原始问题"]
    assert plan_partial.is_multi_hop is False
    assert plan_partial.hyde_document == "本节说明 VGN S99 背光灯效切换方法。"

    # 4. 原 transform() 回归兼容
    reg_plan = await qt.transform("S99灯效怎么调？")
    assert isinstance(reg_plan, QueryPlan)
    assert reg_plan.rewritten_query == "VGN S99 背光灯效与开关位置"

    # 5. 无 API key 时降级 fallback_used=True
    with patch.object(settings.llm, "api_key", ""):
        qt_no_key = QueryTransformer(enable_rewrite=True, enable_hyde=False, enable_multi_hop=False)
        plan_nokey, fb_nokey = await qt_no_key.transform_with_overrides("测试无key")
        assert fb_nokey is True
        assert plan_nokey.rewritten_query == "测试无key"
        assert plan_nokey.sub_queries == ["测试无key"]

    # 6. 模型抛异常时降级 fallback_used=True
    broken_qt = QueryTransformer(
        model=SimpleNamespace(ainvoke=AsyncMock(side_effect=RuntimeError("Bearer sk-secret-999 boom"))),
        enable_rewrite=True,
    )
    plan_err, fb_err = await broken_qt.transform_with_overrides("异常问题")
    assert fb_err is True
    assert plan_err.rewritten_query == "异常问题"


@pytest.mark.asyncio
async def test_dashscope_reranker_trace_threshold_and_sanitized_fallback():
    doc_id = str(uuid4())
    p1 = str(uuid4())
    p2 = str(uuid4())
    p3 = str(uuid4())
    candidates = [
        _make_sub_chunk("c1", p1, doc_id, score=0.032, text="片段1", chunk_index=0),
        _make_sub_chunk("c2", p2, doc_id, score=0.028, text="片段2", chunk_index=1),
        _make_sub_chunk("c3", p3, doc_id, score=0.020, text="片段3", chunk_index=2),
    ]

    # 1. 正常打分：c2 通过阈值排第 1，c1 低于 min_score 被保留并标记 passed_threshold=False，c3 未在 top_n 返回
    fake_resp = httpx.Response(
        200,
        json={
            "output": {
                "results": [
                    {"index": 1, "relevance_score": 0.88},
                    {"index": 0, "relevance_score": 0.10},
                ]
            }
        },
        request=httpx.Request("POST", "https://dashscope.example/rerank"),
    )

    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=fake_resp)
    mock_cm = AsyncMock()
    mock_cm.__aenter__.return_value = mock_client
    mock_cm.__aexit__.return_value = False

    reranker = DashScopeReranker(api_key="sk-fake-test-token", model="gte-rerank-v2")
    with patch("app.rag.reranker.httpx.AsyncClient", return_value=mock_cm):
        trace = await reranker.arerank_with_trace("测试", candidates, top_n=2, min_score=0.15)
        reg = await reranker.arerank("测试", candidates, top_n=2, min_score=0.15)

    assert trace.fallback_used is False
    assert trace.fallback_reason is None
    assert trace.input_count == 3
    assert trace.returned_count == 1
    assert trace.filtered_out_count == 1
    assert [c.chunk_id for c in trace.passed_chunks] == ["c2"]
    assert [c.chunk_id for c in reg] == ["c2"]

    by_cid = {item.chunk.chunk_id: item for item in trace.items}
    assert by_cid["c2"].rerank_rank == 1
    assert by_cid["c2"].rerank_score == pytest.approx(0.88)
    assert by_cid["c2"].passed_threshold is True

    assert by_cid["c1"].rerank_rank == 2
    assert by_cid["c1"].rerank_score == pytest.approx(0.10)
    assert by_cid["c1"].passed_threshold is False

    assert by_cid["c3"].rerank_rank is None
    assert by_cid["c3"].rerank_score is None
    assert by_cid["c3"].passed_threshold is False

    # 2. 无 API Key 时降级为 RRF 且原因脱敏
    no_key_reranker = DashScopeReranker(api_key="", model="gte-rerank-v2")
    nokey_trace = await no_key_reranker.arerank_with_trace("测试", candidates, top_n=2, min_score=0.15)
    assert nokey_trace.fallback_used is True
    assert nokey_trace.fallback_reason is not None
    assert "DASHSCOPE_API_KEY" in nokey_trace.fallback_reason
    assert len(nokey_trace.passed_chunks) == 2
    assert all(item.rerank_score is None and item.rerank_rank is None for item in nokey_trace.items)

    # 3. 上游抛异常（含伪造敏感密钥）时降级原因绝不泄露密钥/Bearer
    secret_str = "sk-super-secret-leak-check-999"
    err_client = AsyncMock()
    err_client.post = AsyncMock(side_effect=RuntimeError(f"Authorization: Bearer {secret_str} failed"))
    err_cm = AsyncMock()
    err_cm.__aenter__.return_value = err_client
    err_cm.__aexit__.return_value = False

    with patch("app.rag.reranker.httpx.AsyncClient", return_value=err_cm):
        err_trace = await reranker.arerank_with_trace("测试", candidates, top_n=2, min_score=0.15)
    assert err_trace.fallback_used is True
    assert err_trace.fallback_reason is not None
    assert secret_str not in err_trace.fallback_reason
    assert "Bearer" not in err_trace.fallback_reason


@pytest.mark.asyncio
async def test_retriever_trace_full_pipeline_modes_and_regression(tmp_path):
    engine, session_factory, ids = await _setup_test_db(tmp_path)
    doc_id = str(ids["doc_id"])
    other_doc_id = str(ids["other_doc_id"])
    p1_id = str(ids["p1_id"])
    p2_id = str(ids["p2_id"])
    p3_id = str(ids["p3_id"])
    p_img_id = str(ids["p_img_id"])

    # Dense 顺序: c2 (p2) rank 1, c1 (p1) rank 2, c3 (p3) rank 3
    # Sparse 顺序: c2 (p2) rank 1, c1 (p1) rank 2
    # => RRF 顺序: c2 rrf_rank=1, c1 rrf_rank=2, c3 rrf_rank=3
    dense_chunks = [
        _make_sub_chunk("c2", p2_id, doc_id, score=0.89, text="有线模式开关在顶部", page=2, chunk_index=1),
        _make_sub_chunk("c1", p1_id, doc_id, score=0.81, text="按键背光 RGB 灯效模式", page=1, chunk_index=0),
        _make_sub_chunk(
            "c3",
            p3_id,
            other_doc_id,
            score=0.50,
            text="七天无理由退货规则",
            category="mall_policy",
            clause_name="商城服务规范",
            product_id=None,
            page=1,
            chunk_index=0,
        ),
    ]
    sparse_chunks = [
        _make_sub_chunk("c2", p2_id, doc_id, score=15.4, text="有线模式开关在顶部", page=2, chunk_index=1, channel="sparse"),
        _make_sub_chunk("c1", p1_id, doc_id, score=11.2, text="按键背光 RGB 灯效模式", page=1, chunk_index=0, channel="sparse"),
    ]
    vs = _DeterministicHybridVectorStore(dense_chunks=dense_chunks, sparse_chunks=sparse_chunks)

    qt = QueryTransformer(
        model=SimpleNamespace(
            ainvoke=AsyncMock(
                return_value=QueryPlan(
                    rewritten_query="VGN S99 有线开关位置与灯效",
                    sub_queries=["VGN S99 有线开关位置"],
                    hyde_document="顶部有线模式拨动开关说明",
                    is_multi_hop=False,
                )
            )
        ),
        enable_rewrite=True,
        enable_hyde=True,
        enable_multi_hop=True,
    )

    # Reranker 将 c1(rrf_rank=2) 升到 rerank_rank=1 (rank_delta=+1)，c2(rrf_rank=1) 降到 rerank_rank=2 (rank_delta=-1)，c3 低于阈值过滤
    fake_rerank_resp = httpx.Response(
        200,
        json={
            "output": {
                "results": [
                    {"index": 1, "relevance_score": 0.94},
                    {"index": 0, "relevance_score": 0.72},
                    {"index": 2, "relevance_score": 0.08},
                ]
            }
        },
        request=httpx.Request("POST", "https://dashscope.example/rerank"),
    )
    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=fake_rerank_resp)
    mock_cm = AsyncMock()
    mock_cm.__aenter__.return_value = mock_client
    mock_cm.__aexit__.return_value = False

    retriever = ParentChunkRetriever(
        vs,  # type: ignore[arg-type]
        query_transformer=qt,
        reranker=DashScopeReranker(api_key="sk-fake-token", model="gte-rerank-v2"),
        session_factory=session_factory,
    )

    try:
        # 1. 全链路 trace（含 rank_delta、过滤项、视觉插图回补）
        with patch("app.rag.reranker.httpx.AsyncClient", return_value=mock_cm):
            trace = await retriever.retrieve_with_trace(
                "VGN S99 有线开关拨到哪？",
                k=2,
                fetch_k=12,
                rerank_top_n=6,
                rerank_min_score=0.15,
                enable_rerank=True,
                enable_image_backfill=True,
            )

        assert trace.rerank_window_size == 24
        assert trace.summary.dense_total_hits == 3
        assert trace.summary.sparse_total_hits == 2
        assert trace.summary.rrf_candidate_count == 3
        assert trace.summary.rerank_input_count == 3
        assert trace.summary.rerank_passed_count == 2
        assert trace.summary.rerank_filtered_count == 1
        assert trace.summary.image_backfill_count == 1
        assert trace.summary.final_parent_count == 3  # 2 regular + 1 backfill

        rrf_by_cid = {c.chunk.chunk_id: c for c in trace.rrf_candidates}
        assert rrf_by_cid["c2"].rrf_rank == 1
        assert rrf_by_cid["c2"].dense_rank == 1
        assert rrf_by_cid["c2"].sparse_rank == 1
        assert rrf_by_cid["c2"].in_rerank_window is True
        assert rrf_by_cid["c3"].sparse_rank is None

        rr_by_cid = {item.chunk.chunk_id: item for item in trace.rerank_stage.items}
        assert rr_by_cid["c1"].rrf_rank == 2
        assert rr_by_cid["c1"].rerank_rank == 1
        assert rr_by_cid["c1"].rank_delta == 1
        assert rr_by_cid["c1"].passed_threshold is True
        assert rr_by_cid["c1"].selected_for_parent is True

        assert rr_by_cid["c2"].rrf_rank == 1
        assert rr_by_cid["c2"].rerank_rank == 2
        assert rr_by_cid["c2"].rank_delta == -1
        assert rr_by_cid["c2"].selected_for_parent is True

        assert rr_by_cid["c3"].passed_threshold is False
        assert rr_by_cid["c3"].selected_for_parent is False

        assert str(trace.final_parents[0].parent.id) == p1_id
        assert trace.final_parents[0].score_source == "rerank"
        assert trace.final_parents[0].is_image_backfill is False
        assert str(trace.final_parents[2].parent.id) == p_img_id
        assert trace.final_parents[2].score_source == "image_backfill"
        assert trace.final_parents[2].is_image_backfill is True
        assert trace.final_parents[2].matched_children == []

        # 2. 关闭 Rerank + 关闭插图回补 + 过滤 categories & doc_id
        vs.calls.clear()
        trace_no_rr = await retriever.retrieve_with_trace(
            "VGN S99 有线开关拨到哪？",
            k=2,
            categories=["product_guide"],
            doc_id=doc_id,
            enable_rerank=False,
            enable_image_backfill=False,
        )
        assert trace_no_rr.rerank_stage.enabled is False
        assert trace_no_rr.rerank_stage.items == []
        assert trace_no_rr.rerank_stage.returned_count == 0
        assert trace_no_rr.summary.image_backfill_count == 0
        assert len(trace_no_rr.final_parents) == 2
        # 按 RRF 顺序：c2(p2) 排第 1，score_source="rrf"
        assert str(trace_no_rr.final_parents[0].parent.id) == p2_id
        assert trace_no_rr.final_parents[0].score_source == "rrf"
        assert all(call["categories"] == ["product_guide"] and call["doc_id"] == doc_id for call in vs.calls)

        # 3. 原 retrieve() 回归测试
        with patch("app.rag.reranker.httpx.AsyncClient", return_value=mock_cm):
            reg_results = await retriever.retrieve("VGN S99 有线开关拨到哪？", k=2)
        assert len(reg_results) == 2
        assert str(reg_results[0].parent.id) == p1_id
        assert reg_results[0].score == pytest.approx(0.94)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_kb_search_debug_endpoint_auth_validation_and_answer_generation(tmp_path):
    engine, session_factory, ids = await _setup_test_db(tmp_path)
    doc_id = str(ids["doc_id"])
    p1_id = str(ids["p1_id"])

    dense_chunks = [
        _make_sub_chunk("c1", p1_id, doc_id, score=0.91, text="Fn+\\| 切换 16 种按键背光 RGB 灯效模式", page=1, chunk_index=0),
    ]
    sparse_chunks = [
        _make_sub_chunk("c1", p1_id, doc_id, score=12.5, text="Fn+\\| 切换 16 种按键背光 RGB 灯效模式", page=1, chunk_index=0, channel="sparse"),
    ]
    vs = _DeterministicHybridVectorStore(dense_chunks=dense_chunks, sparse_chunks=sparse_chunks)
    qt = QueryTransformer(
        model=SimpleNamespace(
            ainvoke=AsyncMock(
                return_value=QueryPlan(
                    rewritten_query="VGN S99 按键背光 RGB 灯效模式",
                    sub_queries=["VGN S99 按键背光 RGB 灯效模式"],
                    hyde_document="Fn+\\| 切换 16 种灯效",
                    is_multi_hop=False,
                )
            )
        ),
        enable_rewrite=True,
        enable_hyde=True,
        enable_multi_hop=True,
    )
    retriever = ParentChunkRetriever(
        vs,  # type: ignore[arg-type]
        query_transformer=qt,
        reranker=DashScopeReranker(api_key="", model="gte-rerank-v2"),
        session_factory=session_factory,
    )

    headers = {"X-Internal-Secret": settings.app.internal_secret, "X-Admin-Id": "1"}
    fastapi_app.state.rag_retriever = retriever
    if hasattr(fastapi_app.state, "kb_debug_answer_model"):
        delattr(fastapi_app.state, "kb_debug_answer_model")

    try:
        transport = httpx.ASGITransport(app=fastapi_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. 鉴权失败 -> 401
            r_missing = await client.post("/internal/cs/admin/kb/search-debug", json={"query": "测试"})
            assert r_missing.status_code == 401
            r_wrong = await client.post(
                "/internal/cs/admin/kb/search-debug",
                headers={"X-Internal-Secret": "wrong-secret"},
                json={"query": "测试"},
            )
            assert r_wrong.status_code == 401

            # 2. 参数越界/非法 -> 422
            for bad_body in [
                {"query": "   "},
                {"query": "测试", "categories": ["invalid_cat"]},
                {"query": "测试", "doc_id": "invalid-uuid"},
                {"query": "测试", "top_k": 0},
                {"query": "测试", "fetch_k": 99},
                {"query": "测试", "rerank_min_score": 1.5},
            ]:
                bad_resp = await client.post(
                    "/internal/cs/admin/kb/search-debug",
                    headers=headers,
                    json=bad_body,
                )
                assert bad_resp.status_code == 422

            # 3. 正常检索调试（generate_answer=False，验证图片 URL 过滤、rerank 无 key 降级为 rrf）
            ok_resp = await client.post(
                "/internal/cs/admin/kb/search-debug",
                headers=headers,
                json={
                    "query": "VGN s99的按键背光RGB灯效有哪些？",
                    "categories": ["product_guide"],
                    "doc_id": doc_id,
                    "generate_answer": False,
                },
            )
            assert ok_resp.status_code == 200
            data = ok_resp.json()
            assert data["query"] == "VGN s99的按键背光RGB灯效有哪些？"
            assert data["effective_params"]["rerank_window_size"] == 24
            assert data["effective_params"]["rerank_top_n"] == 8
            assert data["retrieval_process"]["rerank_stage"]["fallback_used"] is True
            assert data["final_parents"][0]["score_source"] == "rrf"
            # 仅保留 https:// 图片，过滤 javascript: 与相对路径
            imgs = data["final_parents"][0]["images"]
            assert len(imgs) == 1
            assert imgs[0]["url"] == "https://cdn.example.com/kb-assets/s99/rgb.png"
            assert data["generated_answer"] == {
                "enabled": False,
                "model": None,
                "answer": None,
                "elapsed_ms": 0.0,
                "error": None,
            }

            # 4. generate_answer=True 正常生成参考回答
            answer_model = SimpleNamespace(
                model_name="deepseek-chat",
                ainvoke=AsyncMock(return_value=SimpleNamespace(content="根据说明书，Fn+\\| 可切换 16 种 RGB 灯效。")),
            )
            fastapi_app.state.kb_debug_answer_model = answer_model
            ans_resp = await client.post(
                "/internal/cs/admin/kb/search-debug",
                headers=headers,
                json={
                    "query": "VGN s99的按键背光RGB灯效有哪些？",
                    "generate_answer": True,
                },
            )
            assert ans_resp.status_code == 200
            ans_data = ans_resp.json()
            assert ans_data["generated_answer"]["enabled"] is True
            assert ans_data["generated_answer"]["model"] == "deepseek-chat"
            assert "16 种 RGB 灯效" in ans_data["generated_answer"]["answer"]
            assert ans_data["generated_answer"]["error"] is None
            assert ans_data["retrieval_process"]["stage_timings_ms"]["answer_generation"] >= 0.0

            # 5. generate_answer=True 上游模型异常 -> 不中断主响应，脱敏写入 error
            secret_token = "sk-deepseek-fake-secret-777"
            fastapi_app.state.kb_debug_answer_model = SimpleNamespace(
                model_name="deepseek-chat",
                ainvoke=AsyncMock(side_effect=RuntimeError(f"Bearer {secret_token} upstream error")),
            )
            err_ans_resp = await client.post(
                "/internal/cs/admin/kb/search-debug",
                headers=headers,
                json={"query": "VGN s99的按键背光RGB灯效有哪些？", "generate_answer": True},
            )
            assert err_ans_resp.status_code == 200
            err_ans = err_ans_resp.json()
            assert len(err_ans["final_parents"]) == 1
            assert err_ans["generated_answer"]["enabled"] is True
            assert err_ans["generated_answer"]["answer"] is None
            assert err_ans["generated_answer"]["error"] is not None
            assert secret_token not in err_ans["generated_answer"]["error"]
            assert "Bearer" not in err_ans["generated_answer"]["error"]

            # 6. generate_answer=True 无 DEEPSEEK_API_KEY -> 不中断主响应
            delattr(fastapi_app.state, "kb_debug_answer_model")
            with patch.object(settings.llm, "api_key", ""):
                nokey_ans_resp = await client.post(
                    "/internal/cs/admin/kb/search-debug",
                    headers=headers,
                    json={"query": "VGN s99的按键背光RGB灯效有哪些？", "generate_answer": True},
                )
            assert nokey_ans_resp.status_code == 200
            nokey_ans = nokey_ans_resp.json()
            assert nokey_ans["generated_answer"]["enabled"] is True
            assert nokey_ans["generated_answer"]["answer"] is None
            assert "DEEPSEEK_API_KEY" in nokey_ans["generated_answer"]["error"]

            # 7. generate_answer=True 且无召回父块 -> 跳过生成
            empty_resp = await client.post(
                "/internal/cs/admin/kb/search-debug",
                headers=headers,
                json={
                    "query": "不存在的文档问题",
                    "doc_id": str(ids["other_doc_id"]),
                    "generate_answer": True,
                },
            )
            assert empty_resp.status_code == 200
            empty_data = empty_resp.json()
            assert empty_data["final_parents"] == []
            assert empty_data["generated_answer"]["enabled"] is True
            assert "未检索到可用依据" in empty_data["generated_answer"]["error"]

            # 8. 底层检索异常（含敏感 DSN/密钥）-> 返回脱敏 503，绝不泄露 DSN/密钥
            broken_retriever = SimpleNamespace(
                retrieve_with_trace=AsyncMock(
                    side_effect=OperationalError(
                        "SELECT 1",
                        {},
                        Exception("postgresql://user:secret_pwd@127.0.0.1:5432/kada_cs refused"),
                    )
                )
            )
            fastapi_app.state.rag_retriever = broken_retriever
            fail_resp = await client.post(
                "/internal/cs/admin/kb/search-debug",
                headers=headers,
                json={"query": "触发数据库异常"},
            )
            assert fail_resp.status_code == 503
            detail = fail_resp.json()["detail"]
            assert "secret_pwd" not in detail
            assert "postgresql://" not in detail
    finally:
        if hasattr(fastapi_app.state, "rag_retriever"):
            delattr(fastapi_app.state, "rag_retriever")
        if hasattr(fastapi_app.state, "kb_debug_answer_model"):
            delattr(fastapi_app.state, "kb_debug_answer_model")
        await engine.dispose()
