from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
import pytest
from langchain_core.documents import Document
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.modules.chat_thread.models  # noqa: F401
import app.rag.models  # noqa: F401
from app.agents.orchestrator import init_customer_agent
from app.common.models import Base
from app.core.config import APP_ROOT, settings
from app.infra.database import get_session
from app.main import app as fastapi_app
from app.rag.models import ChildChunk, KbDocument, ParentChunk
from app.rag.parser import PdfPageMapper
from app.rag.pipeline import RAGPipeline
from app.rag.query_transform import QueryPlan, QueryTransformer
from app.rag.repository import (
    ChildChunkRepository,
    KbDocumentRepository,
    ParentChunkRepository,
)
from app.rag.reranker import DashScopeReranker
from app.rag.retriever import ParentChunkRetriever
from app.rag.sparse import ChineseBM25SparseEncoder
from app.rag.vector_store import RetrievedSubChunk


class _InMemoryVectorStore:
    """用于离线/在线 RAG 单测的内存 Fake VectorStore（支持按 doc_id / product_id 删旧和双路检索）。"""

    def __init__(self) -> None:
        self.docs: list[Document] = []
        self.sparse = ChineseBM25SparseEncoder()
        self.deleted_docs: list[str] = []
        self.deleted_products: list[int] = []
        self.ensure_called = 0

    def ensure_collection(self, *, recreate_if_incompatible: bool = False) -> None:
        _ = recreate_if_incompatible
        self.ensure_called += 1

    async def adelete_by_doc(self, doc_id) -> None:
        sid = str(doc_id)
        self.deleted_docs.append(sid)
        self.docs = [d for d in self.docs if str(d.metadata.get("doc_id")) != sid]

    async def adelete_by_product(self, product_id: int) -> None:
        self.deleted_products.append(int(product_id))
        self.docs = [d for d in self.docs if d.metadata.get("product_id") != product_id]

    async def aadd_documents(
        self, documents: list[Document], *, recreate_if_incompatible: bool = False
    ) -> list[str]:
        _ = recreate_if_incompatible
        self.docs.extend(documents)
        return [str(d.metadata["chunk_id"]) for d in documents]

    def _to_sub(self, doc: Document, score: float, channel: str) -> RetrievedSubChunk:
        meta = doc.metadata
        return RetrievedSubChunk(
            chunk_id=str(meta["chunk_id"]),
            parent_id=str(meta["parent_id"]),
            doc_id=str(meta["doc_id"]),
            product_id=meta.get("product_id"),
            clause_name=str(meta.get("clause_name") or ""),
            category=str(meta.get("category") or ""),
            section_path=list(meta.get("section_path") or []),
            text=doc.page_content,
            metadata={
                "source": meta["source"],
                "filename": meta["filename"],
                "page": meta["page"],
                "chunk_id": meta["chunk_id"],
                "chunk_index": meta["chunk_index"],
                "total_chunks": meta["total_chunks"],
                "chunk_size": meta["chunk_size"],
            },
            score=score,
            channel=channel,
        )

    async def adense_search(
        self,
        query: str,
        *,
        limit: int = 12,
        product_id: int | None = None,
        categories: list[str] | None = None,
        doc_id: str | None = None,
    ) -> list[RetrievedSubChunk]:
        return await self.asparse_search(
            query,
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
        q_vec = self.sparse.encode_query(query)
        scored: list[RetrievedSubChunk] = []
        for doc in self.docs:
            meta = doc.metadata
            if product_id is not None and meta.get("product_id") != product_id:
                continue
            if categories and meta.get("category") not in categories:
                continue
            if doc_id and str(meta.get("doc_id")) != str(doc_id):
                continue
            d_vec = self.sparse.encode_document(doc.page_content)
            score = sum(q_vec[k] * d_vec.get(k, 0.0) for k in q_vec)
            scored.append(self._to_sub(doc, float(score), "sparse"))
        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[:limit]

    def close(self) -> None:
        pass


def test_chinese_bm25_sparse_encoder():
    encoder = ChineseBM25SparseEncoder()
    assert encoder.encode_document("") == {0: 1e-6}
    assert encoder.encode_query("   ") == {0: 1e-6}

    doc_return = encoder.encode_document("客制化机械键盘拆封后适用七日无理由退货规则")
    doc_shipping = encoder.encode_document("发货时效为付款后48小时内发出，默认顺丰包邮")
    query = encoder.encode_query("键盘拆封七日无理由退货")

    sim_return = sum(query[k] * doc_return.get(k, 0.0) for k in query)
    sim_shipping = sum(query[k] * doc_shipping.get(k, 0.0) for k in query)
    assert sim_return > sim_shipping
    assert all(isinstance(k, int) and k >= 0 for k in doc_return)


def test_rag_singletons_share_vector_store_without_deadlock():
    from app.rag import close_rag, get_rag_pipeline, get_retriever, get_vector_store

    try:
        vs = get_vector_store()
        pipeline = get_rag_pipeline()
        retriever = get_retriever()
        assert pipeline._vector_store is vs
        assert retriever._vector_store is vs
    finally:
        close_rag()


def test_pdf_page_mapper_on_real_knowledge_doc():
    pdf_path = APP_ROOT / "knowledge_docs" / "04_klackcraft_mall_service_policy.pdf"
    mapper = PdfPageMapper.from_pdf(pdf_path)
    assert mapper.total_pages >= 2
    p1 = mapper.resolve_page("总则与适用范围 咔嗒造物商城")
    assert 1 <= p1 <= mapper.total_pages
    p_late = mapper.resolve_page("退款资金、余额与积分退回规则", hint_page=1, char_ratio=0.9)
    assert 1 <= p_late <= mapper.total_pages


@pytest.mark.asyncio
async def test_rag_pipeline_chunking_metadata_parent_child_and_repo(tmp_path):
    db_file = tmp_path / "rag_pipeline.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    sample_md = (
        "# 咔嗒造物商城服务规范\n\n"
        "## 一、发货时效\n"
        "现货外设商品在用户完成付款后48小时内发货，预售客制化套件以商品详情页约定工期为准。\n\n"
        "## 二、七天无理由退货\n"
        "用户签收商品次日起七日内可申请无理由退货，商品及配件需保持完好。"
        + ("客制化轴体拆封后需保持针脚无弯折、无焊接痕迹方可退回。" * 18)
    )

    class _FakeParser:
        def __init__(self, root: Path) -> None:
            self.root = root

        def raw_cache_path(self, doc_id) -> Path:
            return self.root / "markdown" / f"{doc_id}.md"

        def optimized_cache_path(self, doc_id) -> Path:
            return self.root / "markdown" / f"{doc_id}.optimized.md"

        async def parse_pdf(self, pdf_path, *, doc_id=None) -> str:
            _ = pdf_path
            if doc_id is not None:
                p = self.raw_cache_path(doc_id)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(sample_md, encoding="utf-8")
            return sample_md

        def close(self) -> None:
            pass

    # 故意返回被截断的短文本，验证截断保护回退逻辑不会丢失原文
    truncated_optimizer = SimpleNamespace(
        ainvoke=AsyncMock(
            return_value=SimpleNamespace(
                content="# 截断内容",
                response_metadata={"finish_reason": "length"},
            )
        )
    )

    fake_pdf = tmp_path / "04_klackcraft_mall_service_policy.pdf"
    fake_pdf.write_bytes(b"%PDF-1.4 test")

    async with session_factory() as session:
        async with session.begin():
            doc = await KbDocumentRepository(session).create(
                title="咔嗒造物商城服务规范",
                category="mall_policy",
                file_name=fake_pdf.name,
                file_path=str(fake_pdf),
                file_sha256="abc123",
                file_size=len(b"%PDF-1.4 test"),
                mineru_mode="cloud_api",
                status="PENDING",
            )
            doc_id = doc.id

    vector_store = _InMemoryVectorStore()
    pipeline = RAGPipeline(
        vector_store,  # type: ignore[arg-type]
        parser=_FakeParser(tmp_path),  # type: ignore[arg-type]
        optimizer_model=truncated_optimizer,
        session_factory=session_factory,
        storage_dir=tmp_path,
        chunk_size=180,
        chunk_overlap=20,
    )

    updated_doc, parents, children = await pipeline.ingest_document(
        doc_id,
        product_id=8801,
    )
    assert updated_doc.status == "INDEXED"
    assert len(parents) == 2
    assert len(children) >= 3
    assert len(vector_store.docs) == len(children)

    # 验证父块在写库前即生成 ID，且所有子块 parent_id 与父块一致
    parent_ids = {p.id for p in parents}
    for p_idx, p in enumerate(parents):
        assert p.product_id == 8801
        assert p.clause_name == "咔嗒造物商城服务规范"
        assert len(p.section_path) >= 2
        meta = p.to_metadata()
        assert set(meta.keys()) == {
            "source",
            "filename",
            "page",
            "chunk_id",
            "chunk_index",
            "total_chunks",
            "chunk_size",
        }
        assert meta["filename"] == fake_pdf.name
        assert meta["chunk_id"] == str(p.id)
        assert meta["chunk_index"] == p_idx
        assert meta["total_chunks"] == len(parents)
        assert meta["chunk_size"] == len(p.content)

    for c_idx, c in enumerate(children):
        assert c.parent_id in parent_ids
        assert c.product_id == 8801
        c_meta = c.to_metadata()
        assert c_meta["filename"] == fake_pdf.name
        assert c_meta["chunk_id"] == str(c.id)
        assert c_meta["chunk_index"] == c_idx
        assert c_meta["total_chunks"] == len(children)
        assert c_meta["chunk_size"] == len(c.content)

    # 验证 ParentChunkRepository 按产品删除与批量新增能力
    async with session_factory() as session:
        async with session.begin():
            repo = ParentChunkRepository(session)
            fetched = await repo.query_by_ids([str(parents[1].id), str(parents[0].id)])
            assert {x.id for x in fetched} == parent_ids

            await repo.delete_by_product(8801)
        async with session.begin():
            after_del = await ParentChunkRepository(session).query_by_ids([str(parents[0].id)])
            assert after_del == []

    await engine.dispose()


@pytest.mark.asyncio
async def test_retriever_query_transform_rerank_and_parent_lookup(tmp_path):
    db_file = tmp_path / "rag_retrieve.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    doc_id = uuid4()
    p1_id = uuid4()
    p2_id = uuid4()

    async with session_factory() as session:
        async with session.begin():
            session.add(
                KbDocument(
                    id=doc_id,
                    title="咔嗒造物商城服务规范",
                    category="mall_policy",
                    file_name="policy.pdf",
                    status="INDEXED",
                    chunk_count=2,
                )
            )
            await session.flush()
            session.add_all(
                [
                    ParentChunk(
                        id=p1_id,
                        doc_id=doc_id,
                        product_id=None,
                        clause_name="咔嗒造物商城服务规范",
                        category="mall_policy",
                        section_path=["咔嗒造物商城服务规范", "四、退货运费承担规则"],
                        content="非质量原因的七天无理由退货，退回运费由消费者自行承担。",
                        source="knowledge_docs/policy.pdf",
                        filename="policy.pdf",
                        page=2,
                        chunk_id=str(p1_id),
                        chunk_index=0,
                        total_chunks=2,
                        chunk_size=28,
                        metadata_json={},
                    ),
                    ParentChunk(
                        id=p2_id,
                        doc_id=doc_id,
                        product_id=None,
                        clause_name="咔嗒造物商城服务规范",
                        category="mall_policy",
                        section_path=["咔嗒造物商城服务规范", "二、发货时效"],
                        content="现货商品下单后48小时内安排发货。",
                        source="knowledge_docs/policy.pdf",
                        filename="policy.pdf",
                        page=1,
                        chunk_id=str(p2_id),
                        chunk_index=1,
                        total_chunks=2,
                        chunk_size=17,
                        metadata_json={},
                    ),
                ]
            )

    vector_store = _InMemoryVectorStore()
    c1_id = str(uuid4())
    c2_id = str(uuid4())
    await vector_store.aadd_documents(
        [
            Document(
                page_content="咔嗒造物商城服务规范 > 四、退货运费承担规则\n非质量原因的七天无理由退货，退回运费由消费者自行承担。",
                metadata={
                    "chunk_id": c1_id,
                    "parent_id": str(p1_id),
                    "doc_id": str(doc_id),
                    "product_id": None,
                    "clause_name": "咔嗒造物商城服务规范",
                    "category": "mall_policy",
                    "section_path": ["咔嗒造物商城服务规范", "四、退货运费承担规则"],
                    "source": "knowledge_docs/policy.pdf",
                    "filename": "policy.pdf",
                    "page": 2,
                    "chunk_index": 0,
                    "total_chunks": 2,
                    "chunk_size": 52,
                },
            ),
            Document(
                page_content="咔嗒造物商城服务规范 > 二、发货时效\n现货商品下单后48小时内安排发货。",
                metadata={
                    "chunk_id": c2_id,
                    "parent_id": str(p2_id),
                    "doc_id": str(doc_id),
                    "product_id": None,
                    "clause_name": "咔嗒造物商城服务规范",
                    "category": "mall_policy",
                    "section_path": ["咔嗒造物商城服务规范", "二、发货时效"],
                    "source": "knowledge_docs/policy.pdf",
                    "filename": "policy.pdf",
                    "page": 1,
                    "chunk_index": 1,
                    "total_chunks": 2,
                    "chunk_size": 36,
                },
            ),
        ]
    )

    fake_transformer = QueryTransformer(
        model=SimpleNamespace(
            ainvoke=AsyncMock(
                return_value=QueryPlan(
                    rewritten_query="七天无理由退货的退货运费由谁承担？",
                    sub_queries=["七天无理由退货运费承担", "现货商品发货时效"],
                    hyde_document="非商品质量问题的七日无理由退货，往返运费由买家自行承担。",
                    is_multi_hop=True,
                )
            )
        ),
        enable_rewrite=True,
        enable_hyde=True,
        enable_multi_hop=True,
    )

    # 模拟 Reranker 优先将 p1 排第一、p2 排第二
    class _FakeReranker(DashScopeReranker):
        async def arerank(self, query, candidates, *, top_n, min_score=0.0):
            _ = (query, min_score)
            ordered = sorted(
                candidates,
                key=lambda x: 0 if x.parent_id == str(p1_id) else 1,
            )
            return [replace(item, score=0.92 if item.parent_id == str(p1_id) else 0.65) for item in ordered[:top_n]]

    retriever = ParentChunkRetriever(
        vector_store,  # type: ignore[arg-type]
        query_transformer=fake_transformer,
        reranker=_FakeReranker(api_key=""),
        session_factory=session_factory,
    )
    results = await retriever.retrieve("买错了退货谁出邮费，几天发货？", k=2)
    assert len(results) == 2
    assert results[0].parent.id == p1_id
    assert results[0].score == pytest.approx(0.92)
    assert results[0].matched_children[0].metadata["page"] == 2
    assert results[1].parent.id == p2_id

    await engine.dispose()


@pytest.mark.asyncio
async def test_kb_admin_endpoints_and_chunk_viewer(tmp_path):
    db_file = tmp_path / "kb_admin.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    async def override_get_session():
        async with session_factory() as session:
            yield session

    doc_id = uuid4()
    parent_id = uuid4()
    child_id = uuid4()

    async with session_factory() as session:
        async with session.begin():
            session.add(
                KbDocument(
                    id=doc_id,
                    title="网络购买商品七日无理由退货暂行办法",
                    category="consumer_law",
                    file_name="03_online_7day_no_reason_return_measures.pdf",
                    file_path=str(APP_ROOT / "knowledge_docs" / "03_online_7day_no_reason_return_measures.pdf"),
                    file_sha256="sha-test-03",
                    file_size=12345,
                    mineru_mode="cloud_api",
                    status="INDEXED",
                    chunk_count=1,
                )
            )
            await session.flush()
            p_meta = {
                "source": "knowledge_docs/03_online_7day_no_reason_return_measures.pdf",
                "filename": "03_online_7day_no_reason_return_measures.pdf",
                "page": 1,
                "chunk_id": str(parent_id),
                "chunk_index": 0,
                "total_chunks": 1,
                "chunk_size": 18,
            }
            session.add(
                ParentChunk(
                    id=parent_id,
                    doc_id=doc_id,
                    product_id=None,
                    clause_name="网络购买商品七日无理由退货暂行办法",
                    category="consumer_law",
                    section_path=["网络购买商品七日无理由退货暂行办法", "第一章 总则"],
                    content="第一条 为保障消费者合法权益，制定本办法。",
                    **p_meta,
                    metadata_json=p_meta,
                )
            )
            await session.flush()
            c_meta = {
                "source": "knowledge_docs/03_online_7day_no_reason_return_measures.pdf",
                "filename": "03_online_7day_no_reason_return_measures.pdf",
                "page": 1,
                "chunk_id": str(child_id),
                "chunk_index": 0,
                "total_chunks": 1,
                "chunk_size": 44,
            }
            session.add(
                ChildChunk(
                    id=child_id,
                    parent_id=parent_id,
                    doc_id=doc_id,
                    product_id=None,
                    clause_name="网络购买商品七日无理由退货暂行办法",
                    category="consumer_law",
                    section_path=["网络购买商品七日无理由退货暂行办法", "第一章 总则"],
                    content="网络购买商品七日无理由退货暂行办法 > 第一章 总则\n第一条 为保障消费者合法权益，制定本办法。",
                    **c_meta,
                    metadata_json=c_meta,
                )
            )

    md_dir = tmp_path / "markdown"
    md_dir.mkdir(parents=True, exist_ok=True)
    (md_dir / f"{doc_id}.optimized.md").write_text("# 网络购买商品七日无理由退货暂行办法\n## 第一章 总则\n第一条", encoding="utf-8")

    fastapi_app.dependency_overrides[get_session] = override_get_session
    fastapi_app.state.kb_storage_dir = str(tmp_path)
    headers = {"X-Internal-Secret": settings.app.internal_secret, "X-Admin-Id": "1"}

    try:
        transport = httpx.ASGITransport(app=fastapi_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            unauth = await client.get("/internal/cs/admin/kb/documents")
            assert unauth.status_code == 401

            list_resp = await client.get("/internal/cs/admin/kb/documents", headers=headers)
            assert list_resp.status_code == 200
            item = list_resp.json()["items"][0]
            assert item["parent_chunk_count"] == 1
            assert item["child_chunk_count"] == 1

            tree_resp = await client.get(
                f"/internal/cs/admin/kb/documents/{doc_id}/chunks?view=tree",
                headers=headers,
            )
            assert tree_resp.status_code == 200
            tree_data = tree_resp.json()
            assert tree_data["parent_total"] == 1
            assert tree_data["child_total"] == 1
            parent_item = tree_data["parent_chunks"][0]
            assert parent_item["metadata"]["filename"] == "03_online_7day_no_reason_return_measures.pdf"
            assert parent_item["metadata"]["page"] == 1
            assert parent_item["children"][0]["parent_id"] == str(parent_id)
            assert parent_item["children"][0]["metadata"]["chunk_id"] == str(child_id)

            child_resp = await client.get(
                f"/internal/cs/admin/kb/documents/{doc_id}/chunks?view=child&parent_id={parent_id}",
                headers=headers,
            )
            assert child_resp.status_code == 200
            assert len(child_resp.json()["child_chunks"]) == 1

            md_resp = await client.get(
                f"/internal/cs/admin/kb/documents/{doc_id}/markdown",
                headers=headers,
            )
            assert md_resp.status_code == 200
            assert md_resp.json()["source_type"] == "optimized"
            assert "第一章 总则" in md_resp.json()["markdown"]
    finally:
        fastapi_app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_after_sales_rag_chat_sse_flow(tmp_path):
    """验证 after_sales 意图触发工具检索并流式推送依据条款生成的回答，不泄露工具调用 JSON。"""
    from app.agents.schemas import RouteResult
    from tests.test_mvp import _parse_sse_frames

    db_file = tmp_path / "rag_chat.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    async def override_get_session():
        async with session_factory() as session:
            yield session

    fake_parent = ParentChunk(
        id=uuid4(),
        doc_id=uuid4(),
        product_id=None,
        clause_name="咔嗒造物商城服务规范",
        category="mall_policy",
        section_path=["咔嗒造物商城服务规范", "四、退货运费承担规则"],
        content="非质量原因的七天无理由退货，退回运费由消费者承担；质量问题由商城承担。",
        source="knowledge_docs/04_klackcraft_mall_service_policy.pdf",
        filename="04_klackcraft_mall_service_policy.pdf",
        page=2,
        chunk_id="p-fake",
        chunk_index=0,
        total_chunks=1,
        chunk_size=36,
        metadata_json={},
    )
    fake_retriever = SimpleNamespace(
        retrieve=AsyncMock(
            return_value=[
                SimpleNamespace(
                    parent=fake_parent,
                    score=0.91,
                    matched_children=[SimpleNamespace(metadata={"page": 2})],
                )
            ]
        )
    )

    async def _fake_advisor(state):
        _ = state
        return {
            "messages": [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "retrieve_policy_clause",
                            "args": {"query": "七天无理由退货运费"},
                            "id": "call_1",
                            "type": "tool_call",
                        }
                    ],
                ),
                ToolMessage(content="非质量原因由消费者承担运费", tool_call_id="call_1"),
                AIMessage(content="根据《咔嗒造物商城服务规范》第2页，非质量原因七天无理由退货的退回运费由消费者承担。"),
            ]
        }

    checkpointer = MemorySaver()
    with (
        patch("app.agents.after_sales_advisor.create_agent", return_value=_fake_advisor),
        patch(
            "app.agents.intent_router.IntentRouter.route_model",
            new=SimpleNamespace(
                invoke=lambda _msgs: RouteResult(intent="after_sales", reason="售后运费规则咨询")
            ),
        ),
        patch("app.agents.tools.get_retriever", return_value=fake_retriever),
    ):
        # 直接验证工具输出格式
        from app.agents.tools import retrieve_policy_clause

        tool_out = await retrieve_policy_clause.ainvoke({"query": "退货运费"})
        assert "咔嗒造物商城服务规范" in tool_out
        assert "第 2 页" in tool_out

        agent = await init_customer_agent(checkpointer)
        fastapi_app.state.agent = agent
        fastapi_app.dependency_overrides[get_session] = override_get_session
        try:
            transport = httpx.ASGITransport(app=fastapi_app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                t_resp = await client.post(
                    "/api/v1/chat-threads",
                    headers={"x-user-id": "1001"},
                    json={"title": "退货运费咨询"},
                )
                thread_id = t_resp.json()["id"]
                sse_resp = await client.post(
                    "/api/v1/chat",
                    headers={"x-user-id": "1001"},
                    json={"thread_id": thread_id, "message": "七天无理由退货谁出运费？"},
                )
                assert sse_resp.status_code == 200
                frames = _parse_sse_frames(sse_resp.text)
                assert frames[-1] == ("done", "END")
                text = "".join(data for ev, data in frames if ev == "message")
                assert "第2页" in text
                assert "call_1" not in text
        finally:
            fastapi_app.dependency_overrides.clear()
            await engine.dispose()


def test_sanitize_customer_clause_text_strips_internal_db_fields():
    from app.agents.tools import sanitize_customer_clause_text

    raw_policy = (
        "1. 订单支付超时倒计时：待支付订单（订单生成 paid=0,status=0）后开启 30 分钟倒计时，"
        "前往 /order\\_payment?orderNo=...页面完成支付。\n"
        "2. 自助售后申请通道（已收货/已评价 paid=1, status=2 或 ${ \\mathsf { StQtus } } { = } 3 )$ ）："
        "仅当处于待评价（paid=1, status=2）或已完成（paid=1, status=3）且 (can\\_apply\\_after\\_sale=true) 时可自助申请。\n"
        "3. 待发货及未签收（paid=1, status=0 待发货；paid=1, status=1 已发货待签收，前端展示待收货）"
        "不支持前端自助售后（can_apply_after_sale=false）。\n"
        "4. 退款资金退回用户账户余额（now\\_money），抵扣积分退回积分账户（integral），记录快递单号（expressNo），7 个工作日内完成。"
    )
    sanitized = sanitize_customer_clause_text(raw_policy)
    for forbidden in (
        "paid=",
        "status=",
        "now_money",
        "now\\_money",
        "integral",
        "expressNo",
        "can_apply_after_sale",
        "can\\_apply\\_after\\_sale",
        "order_payment",
        "StQtus",
        "()",
        "（）",
    ):
        assert forbidden not in sanitized, f"不应包含内部字段 {forbidden}: {sanitized}"

    assert "30 分钟倒计时" in sanitized
    assert "「订单支付」页面" in sanitized
    assert "已收货/已评价" in sanitized
    assert ")$" not in sanitized
    assert "待发货" in sanitized
    assert "待收货" in sanitized
    assert "用户账户余额" in sanitized
    assert "积分账户" in sanitized
    assert "7 个工作日内完成" in sanitized


def test_vector_store_zilliz_cloud_token_and_autoindex():
    from unittest.mock import MagicMock

    from app.rag.vector_store import HybridMilvusVectorStore

    def _make_fake_client():
        fake_client = MagicMock()
        fake_client.has_collection.return_value = False
        added_indexes = []

        class _FakeIndexParams:
            def add_index(self, **kwargs):
                added_indexes.append(kwargs)

        fake_client.prepare_index_params.return_value = _FakeIndexParams()
        fake_client.search.return_value = [[]]
        return fake_client, added_indexes

    fake_embeddings = SimpleNamespace(
        embed_query=lambda _q: [0.1, 0.2],
        embed_documents=lambda texts: [[0.1, 0.2] for _ in texts],
    )

    # 1. Zilliz Cloud Serverless：传递 token，使用 AUTOINDEX，检索参数置空
    cloud_client, cloud_indexes = _make_fake_client()
    with patch("app.rag.vector_store.MilvusClient", return_value=cloud_client) as mock_cls:
        cloud_store = HybridMilvusVectorStore(
            uri="https://in03-demo.serverless.ali-cn-hangzhou.cloud.zilliz.com.cn",
            token="zilliz-secret",
            embeddings=fake_embeddings,
            dim=2,
        )
        assert cloud_store._is_cloud_uri() is True
        cloud_store._dense_search_sync([0.1, 0.2], limit=5, filter_expr="")
        cloud_store._sparse_search_sync({1: 0.5}, limit=5, filter_expr="")

    mock_cls.assert_called_once_with(
        uri="https://in03-demo.serverless.ali-cn-hangzhou.cloud.zilliz.com.cn",
        token="zilliz-secret",
    )
    assert cloud_indexes == [
        {"field_name": "dense", "index_type": "AUTOINDEX", "metric_type": "COSINE"},
        {"field_name": "sparse", "index_type": "AUTOINDEX", "metric_type": "IP"},
    ]
    dense_call = cloud_client.search.call_args_list[0].kwargs
    sparse_call = cloud_client.search.call_args_list[1].kwargs
    assert dense_call["search_params"] == {"metric_type": "COSINE", "params": {}}
    assert sparse_call["search_params"] == {"metric_type": "IP", "params": {}}

    # 2. 本地自建 Milvus：不传 token，保留 HNSW + SPARSE_INVERTED_INDEX 与 ef/drop_ratio_search
    local_client, local_indexes = _make_fake_client()
    with patch("app.rag.vector_store.MilvusClient", return_value=local_client) as mock_cls:
        local_store = HybridMilvusVectorStore(
            uri="http://127.0.0.1:19530",
            token="",
            embeddings=fake_embeddings,
            dim=2,
        )
        assert local_store._is_cloud_uri() is False
        local_store._dense_search_sync([0.1, 0.2], limit=5, filter_expr="")
        local_store._sparse_search_sync({1: 0.5}, limit=5, filter_expr="")

    mock_cls.assert_called_once_with(uri="http://127.0.0.1:19530")
    assert local_indexes == [
        {
            "field_name": "dense",
            "index_type": "HNSW",
            "metric_type": "COSINE",
            "params": {"M": 16, "efConstruction": 200},
        },
        {
            "field_name": "sparse",
            "index_type": "SPARSE_INVERTED_INDEX",
            "metric_type": "IP",
            "params": {"drop_ratio_build": 0.1},
        },
    ]
    dense_call = local_client.search.call_args_list[0].kwargs
    sparse_call = local_client.search.call_args_list[1].kwargs
    assert dense_call["search_params"] == {"metric_type": "COSINE", "params": {"ef": 64}}
    assert sparse_call["search_params"] == {"metric_type": "IP", "params": {"drop_ratio_search": 0.1}}

