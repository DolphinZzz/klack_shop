from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.rag.models  # noqa: F401
from app.common.models import Base
from app.rag.repository import KbDocumentRepository


def test_rag_settings_vl_and_asset_defaults():
    from app.core.config import RAGSettings

    s = RAGSettings(_env_file=None)
    assert s.vl_model == "qwen3-vl-plus"
    assert s.vl_timeout_seconds == 120
    assert s.vl_high_resolution is True
    assert s.manual_render_dpi == 300
    assert s.kb_asset_endpoint == ""
    assert s.kb_asset_access_key == ""
    assert s.kb_asset_secret_key == ""
    assert s.kb_asset_bucket == "klackcraft"
    assert s.kb_asset_secure is False
    assert s.kb_asset_public_base_url == ""


@pytest.mark.asyncio
async def test_kb_document_panels_per_page_default_and_create(tmp_path):
    db_file = tmp_path / "manual_doc.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    try:
        async with session_factory() as session:
            async with session.begin():
                repo = KbDocumentRepository(session)
                doc = await repo.create(
                    title="V98Pro V3 说明书",
                    category="product_guide",
                    panels_per_page=4,
                )
                assert doc.panels_per_page == 4

                doc2 = await repo.create(
                    title="商城售后规范",
                    category="mall_policy",
                )
                assert doc2.panels_per_page == 1

                from app.modules.kb_admin.schemas import KbDocumentResponse

                resp = KbDocumentResponse.from_orm_model(doc)
                assert resp.panels_per_page == 4
                resp2 = KbDocumentResponse.from_orm_model(doc2)
                assert resp2.panels_per_page == 1
    finally:
        await engine.dispose()


def test_render_panels_splits_equal_strips_with_reference_text(tmp_path):
    from app.rag.manual_pages import render_panels
    from tests.manual_fixtures import make_folded_pdf

    pdf = make_folded_pdf(tmp_path / "m.pdf", panels=4)
    panels = render_panels(pdf, 4, dpi=72)
    assert [(p.page, p.panel) for p in panels] == [(1, 1), (1, 2), (1, 3), (1, 4)]
    for i, p in enumerate(panels, start=1):
        assert f"PANEL-1-{i}" in p.reference_text
        assert all(f"PANEL-1-{j}" not in p.reference_text for j in range(1, 5) if j != i)
        assert abs((p.rect[2] - p.rect[0]) - 842 / 4) < 0.5
        assert p.jpeg[:2] == b"\xff\xd8"


def test_render_panels_single_panel_and_invalid_count(tmp_path):
    from app.rag.manual_pages import render_panels
    from tests.manual_fixtures import make_folded_pdf

    pdf = make_folded_pdf(tmp_path / "m.pdf", panels=4)
    assert len(render_panels(pdf, 1, dpi=72)) == 1
    with pytest.raises(ValueError):
        render_panels(pdf, 0, dpi=72)
    with pytest.raises(ValueError):
        render_panels(pdf, 7, dpi=72)


def test_crop_figure_returns_png_and_rejects_degenerate_bbox(tmp_path):
    from app.rag.manual_pages import crop_figure, render_panels
    from tests.manual_fixtures import make_folded_pdf

    pdf = make_folded_pdf(tmp_path / "m.pdf", panels=4)
    panel = render_panels(pdf, 4, dpi=72)[1]
    cropped = crop_figure(pdf, panel, (0, 0, 500, 500), dpi=72)
    assert cropped is not None and cropped[:4] == b"\x89PNG"
    assert crop_figure(pdf, panel, (0, 0, 5, 5), dpi=72) is None  # 面积 < 栏面积 1%
    assert crop_figure(pdf, panel, (600, 600, 400, 400), dpi=72) is None  # 坐标颠倒
    # 越界坐标钳制后仍有效时可正常裁剪
    clamped = crop_figure(pdf, panel, (-50, -20, 1200, 800), dpi=72)
    assert clamped is not None and clamped[:4] == b"\x89PNG"


def _fake_openai(contents: list[str]):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    responses = [
        SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=c))])
        for c in contents
    ]
    create = AsyncMock(side_effect=responses)
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def _panel(*, page: int = 1, panel: int = 1, ref: str = "参考内容"):
    from app.rag.manual_pages import PanelImage

    return PanelImage(
        page=page,
        panel=panel,
        rect=(0.0, 0.0, 210.5, 400.0),
        jpeg=b"\xff\xd8\xff\xd9",
        reference_text=ref,
    )


def _section(
    title: str,
    *,
    subsection: str = "",
    body: str = "",
    questions: list[str] | None = None,
    keys: list[str] | None = None,
    figures: list | None = None,
    continues: bool = False,
    page: int = 1,
    panel: int = 1,
):
    from app.rag.manual_vision import ManualSection

    return ManualSection(
        title=title,
        subsection=subsection,
        body=body,
        questions=list(questions or []),
        keys=list(keys or []),
        figures=list(figures or []),
        continues_previous=continues,
        page=page,
        panel=panel,
    )


def test_parse_vision_response_handles_fence_and_defaults():
    from app.rag.manual_vision import parse_vision_response

    raw = '```json\n{"sections":[{"title":"03 连接模式","subsection":"USB有线模式","body":"拨到【USB有线档（⊇图标）】档位"}]}\n```'
    [s] = parse_vision_response(raw, page=1, panel=2)
    assert (s.title, s.subsection, s.page, s.panel) == ("03 连接模式", "USB有线模式", 1, 2)
    assert s.questions == [] and s.keys == [] and s.figures == [] and s.continues_previous is False


def test_parse_vision_response_clamps_and_drops_bbox():
    from app.rag.manual_vision import parse_vision_response

    raw = (
        '{"sections":[{"title":"02 设置","body":"x","figures":['
        '{"bbox":[-10,20,1200,900],"caption":"俯视图","show_to_user":true},'
        '{"bbox":[500,500,400,600],"caption":"坏框"}'
        ']}] }'
    )
    [s] = parse_vision_response(raw, page=1, panel=2)
    assert [f.bbox for f in s.figures] == [(0, 20, 1000, 900)]
    assert s.figures[0].page == 1 and s.figures[0].panel == 2


def test_parse_vision_response_rejects_invalid_json():
    from app.rag.manual_vision import parse_vision_response

    with pytest.raises(ValueError):
        parse_vision_response("抱歉我无法识别", page=1, panel=1)


def test_merge_continuations():
    from app.rag.manual_vision import merge_continuations

    a = _section("03 连接模式", body="A", keys=["FN+4"], page=1, panel=2)
    b = _section("03 连接模式", body="B", keys=["FN+4", "FN+1"], continues=True, page=1, panel=3)
    first = _section("04 充电", body="C", continues=True, page=1, panel=4)
    assert [x.body for x in merge_continuations([first])] == ["C"]
    [m] = merge_continuations([a, b])
    assert m.body == "A\n\nB" and m.keys == ["FN+4", "FN+1"]


@pytest.mark.asyncio
async def test_reader_sends_image_and_reference_text():
    from app.rag.manual_vision import QwenVLManualReader

    client = _fake_openai(['{"sections":[]}'])
    out = await QwenVLManualReader(client=client, model="qwen3-vl-plus").read_panel(
        _panel(ref="参考文字"), doc_title="V98Pro V3"
    )
    assert out == []
    kwargs = client.chat.completions.create.call_args.kwargs
    assert kwargs["model"] == "qwen3-vl-plus" and kwargs["temperature"] == 0
    assert kwargs["extra_body"] == {"vl_high_resolution_images": True}
    user = kwargs["messages"][1]["content"]
    assert "参考原文：\n参考文字" in user[0]["text"]
    assert user[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


@pytest.mark.asyncio
async def test_reader_retry_then_fallback():
    from app.rag.manual_vision import QwenVLManualReader

    ok = await QwenVLManualReader(
        client=_fake_openai(["坏", '{"sections":[{"title":"05 电量","body":"b"}]}'])
    ).read_panel(_panel(), doc_title="d")
    assert [s.title for s in ok] == ["05 电量"]
    fb = await QwenVLManualReader(client=_fake_openai(["坏", "还是坏"])).read_panel(
        _panel(page=1, panel=2, ref="原文"), doc_title="d"
    )
    assert [(s.title, s.body) for s in fb] == [("第1页第2栏", "原文")]
    empty = await QwenVLManualReader(client=_fake_openai(["坏", "坏"])).read_panel(
        _panel(ref="  "), doc_title="d"
    )
    assert empty == []


def test_minio_asset_store_put_and_delete_prefix():
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from app.rag.asset_store import MinioAssetStore

    fake = MagicMock()
    fake.list_objects.return_value = [SimpleNamespace(object_name="kb-assets/d/s00-f0.png")]
    store = MinioAssetStore(
        endpoint="127.0.0.1:9000",
        access_key="a",
        secret_key="b",
        bucket="klackcraft",
        public_base_url="http://127.0.0.1:9000/klackcraft/",
        client=fake,
    )
    url = store.put("kb-assets/d/s00-f0.png", b"png", "image/png")
    assert url == "http://127.0.0.1:9000/klackcraft/kb-assets/d/s00-f0.png"
    args, kwargs = fake.put_object.call_args
    assert args[:2] == ("klackcraft", "kb-assets/d/s00-f0.png")
    assert kwargs["length"] == 3 and kwargs["content_type"] == "image/png"
    store.delete_prefix("kb-assets/d/")
    fake.list_objects.assert_called_with("klackcraft", prefix="kb-assets/d/", recursive=True)
    fake.remove_object.assert_called_with("klackcraft", "kb-assets/d/s00-f0.png")


def test_build_asset_store_none_when_unconfigured():
    from app.core.config import RAGSettings
    from app.rag.asset_store import build_asset_store

    assert build_asset_store(RAGSettings(_env_file=None)) is None


def test_build_manual_chunks_parent_child_and_images():
    from uuid import uuid4

    from langchain_text_splitters import RecursiveCharacterTextSplitter

    from app.rag.manual_chunker import build_manual_chunks
    from app.rag.manual_vision import ManualFigure, ManualSection
    from app.rag.models import KbDocument

    doc = KbDocument(id=uuid4(), title="VGN V98Pro V3 说明书", category="product_guide")
    fig_show = ManualFigure(
        bbox=(0, 0, 500, 500),
        caption="键盘左侧模式开关位置",
        show_to_user=True,
        page=1,
        panel=2,
    )
    fig_hide = ManualFigure(
        bbox=(0, 0, 300, 300),
        caption="FN 键图标",
        show_to_user=False,
        page=1,
        panel=2,
    )
    sec = ManualSection(
        title="03 连接模式",
        subsection="USB有线模式",
        body="将模式开关拨动到【USB有线档（⊇图标）】档位。",
        questions=["有线怎么连", "插线没反应"],
        keys=[],
        figures=[fig_show, fig_hide],
        continues_previous=False,
        page=1,
        panel=2,
    )
    url = "http://127.0.0.1:9000/klackcraft/kb-assets/x/s00-f0.png"
    parents, child_orms, child_docs = build_manual_chunks(
        [sec],
        doc=doc,
        product_id=None,
        source="s.pdf",
        filename="s.pdf",
        figure_urls={(0, 0): url},
        child_splitter=RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=50),
    )
    [p] = parents
    assert p.section_path == ["VGN V98Pro V3 说明书", "03 连接模式", "USB有线模式"]
    assert p.content.startswith("VGN V98Pro V3 说明书 > 03 连接模式 > USB有线模式\n")
    assert "【图示】键盘左侧模式开关位置" in p.content and "【图示】FN 键图标" in p.content
    assert p.metadata_json["images"] == [{"url": url, "caption": "键盘左侧模式开关位置"}]
    assert p.metadata_json["questions"] == ["有线怎么连", "插线没反应"] and p.metadata_json["panel"] == 2
    assert p.category == "product_guide" and p.page == 1
    assert any(c.content.endswith("常见问法：有线怎么连；插线没反应") for c in child_orms)
    assert all(c.content.startswith("VGN V98Pro V3 说明书 > 03 连接模式 > USB有线模式\n") for c in child_orms)
    assert [d.metadata["chunk_index"] for d in child_docs] == list(range(len(child_docs)))
    assert {d.metadata["total_chunks"] for d in child_docs} == {len(child_docs)}
    assert all(d.metadata["parent_id"] == str(p.id) for d in child_docs)
    expected_child_keys = {
        "parent_id",
        "doc_id",
        "product_id",
        "clause_name",
        "category",
        "section_path",
        "source",
        "filename",
        "page",
        "chunk_id",
        "chunk_index",
        "total_chunks",
        "chunk_size",
    }
    assert all(set(d.metadata.keys()) == expected_child_keys for d in child_docs)


class _ExplodingParser:
    """只要调用 MinerU parse_pdf 就立刻失败，用于验证说明书流程不经过 MinerU。"""

    def __init__(self, root) -> None:
        self.root = root

    def raw_cache_path(self, doc_id):
        return self.root / "markdown" / f"{doc_id}.md"

    def optimized_cache_path(self, doc_id):
        return self.root / "markdown" / f"{doc_id}.optimized.md"

    async def parse_pdf(self, pdf_path, *, doc_id=None) -> str:
        raise AssertionError(f"product_guide 不应调用 MinerU parse_pdf: {pdf_path}, {doc_id}")

    def close(self) -> None:
        pass


class _FakeReader:
    def __init__(self, mapping: dict[tuple[int, int], list]) -> None:
        self.mapping = mapping
        self.calls = 0

    async def read_panel(self, panel, *, doc_title: str):
        _ = doc_title
        self.calls += 1
        return list(self.mapping.get((panel.page, panel.panel), []))


class _FakeAssetStore:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def put(self, key: str, data: bytes, content_type: str) -> str:
        self.calls.append(("put", key, len(data), content_type))
        return f"http://cdn/{key}"

    def delete_prefix(self, prefix: str) -> None:
        self.calls.append(("delete_prefix", prefix))


async def _setup_manual_pipeline_fixture(tmp_path, *, reader, asset_store):
    from app.rag.pipeline import RAGPipeline
    from tests.manual_fixtures import make_folded_pdf
    from tests.test_rag import _InMemoryVectorStore

    db_file = tmp_path / "manual_pipeline.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    pdf = make_folded_pdf(tmp_path / "v98pro_manual.pdf", panels=4)
    async with session_factory() as session:
        async with session.begin():
            doc = await KbDocumentRepository(session).create(
                title="VGN V98Pro V3 说明书",
                category="product_guide",
                file_name=pdf.name,
                file_path=str(pdf),
                file_sha256="manual-sha-01",
                file_size=pdf.stat().st_size,
                panels_per_page=4,
                status="PENDING",
            )

    vs = _InMemoryVectorStore()
    pipeline = RAGPipeline(
        vs,  # type: ignore[arg-type]
        parser=_ExplodingParser(tmp_path),  # type: ignore[arg-type]
        manual_reader=reader,  # type: ignore[arg-type]
        asset_store=asset_store,
        session_factory=session_factory,
        storage_dir=tmp_path,
    )
    return engine, session_factory, doc, pipeline, vs


@pytest.mark.asyncio
async def test_manual_ingest_end_to_end(tmp_path):
    from app.rag.manual_vision import ManualFigure

    reader = _FakeReader(
        {
            (1, 1): [],
            (1, 2): [
                _section(
                    "03 连接模式",
                    subsection="USB有线模式",
                    body="拨到【USB有线档（⊇图标）】档位",
                    figures=[ManualFigure((0, 0, 600, 600), "键盘俯视图", True, 1, 2)],
                    page=1,
                    panel=2,
                )
            ],
            (1, 3): [
                _section(
                    "03 连接模式",
                    subsection="USB有线模式",
                    body="续写",
                    continues=True,
                    page=1,
                    panel=3,
                )
            ],
            (1, 4): [
                _section(
                    "05 无线模式下电量查询",
                    body="按住 FN + 右Ctrl",
                    keys=["FN+右Ctrl"],
                    page=1,
                    panel=4,
                )
            ],
        }
    )
    store = _FakeAssetStore()
    engine, _sf, doc, pipeline, _vs = await _setup_manual_pipeline_fixture(
        tmp_path, reader=reader, asset_store=store
    )
    try:
        updated, parents, children = await pipeline.ingest_document(doc.id)
        assert updated.status == "INDEXED" and len(parents) == 2 and len(children) >= 2
        assert "拨到【USB有线档（⊇图标）】档位\n\n续写" in parents[0].content
        assert store.calls[0] == ("delete_prefix", f"kb-assets/{doc.id}/")
        assert store.calls[1][:2] == ("put", f"kb-assets/{doc.id}/s00-f0.png")
        assert parents[0].metadata_json["images"] == [
            {"url": f"http://cdn/kb-assets/{doc.id}/s00-f0.png", "caption": "键盘俯视图"}
        ]
        assert (tmp_path / "manual" / str(doc.id) / "p1-2.json").exists()
        review = pipeline._parser.optimized_cache_path(doc.id).read_text(encoding="utf-8")
        assert "## 03 连接模式" in review and "### USB有线模式" in review
        assert f"![键盘俯视图](http://cdn/kb-assets/{doc.id}/s00-f0.png)" in review
        assert reader.calls == 4

        await pipeline.ingest_document(doc.id, use_cached_markdown=True)
        assert reader.calls == 4  # 读缓存，没有再调用模型
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_manual_ingest_without_asset_store(tmp_path):
    from app.rag.manual_vision import ManualFigure

    reader = _FakeReader(
        {
            (1, 1): [],
            (1, 2): [
                _section(
                    "03 连接模式",
                    subsection="USB有线模式",
                    body="拨到【USB有线档（⊇图标）】档位",
                    figures=[ManualFigure((0, 0, 600, 600), "键盘俯视图", True, 1, 2)],
                    page=1,
                    panel=2,
                )
            ],
            (1, 3): [],
            (1, 4): [],
        }
    )
    engine, _sf, doc, pipeline, _vs = await _setup_manual_pipeline_fixture(
        tmp_path, reader=reader, asset_store=None
    )
    try:
        updated, parents, _children = await pipeline.ingest_document(doc.id)
        assert updated.status == "INDEXED"
        assert all(p.metadata_json["images"] == [] for p in parents)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_manual_delete_document_cleans_assets_and_cache(tmp_path):
    reader = _FakeReader(
        {
            (1, 1): [_section("01 概览", body="说明内容", page=1, panel=1)],
            (1, 2): [],
            (1, 3): [],
            (1, 4): [],
        }
    )
    store = _FakeAssetStore()
    engine, _sf, doc, pipeline, _vs = await _setup_manual_pipeline_fixture(
        tmp_path, reader=reader, asset_store=store
    )
    try:
        await pipeline.ingest_document(doc.id)
        assert (tmp_path / "manual" / str(doc.id)).exists()
        deleted = await pipeline.delete_document(doc.id)
        assert deleted is True
        assert ("delete_prefix", f"kb-assets/{doc.id}/") in store.calls[-1:]
        assert not (tmp_path / "manual" / str(doc.id)).exists()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_manual_ingest_empty_sections_fails_loudly(tmp_path):
    reader = _FakeReader({(1, 1): [], (1, 2): [], (1, 3): [], (1, 4): []})
    engine, session_factory, doc, pipeline, _vs = await _setup_manual_pipeline_fixture(
        tmp_path, reader=reader, asset_store=None
    )
    try:
        with pytest.raises(ValueError):
            await pipeline.ingest_document(doc.id)
        async with session_factory() as session:
            saved = await KbDocumentRepository(session).get_by_id(doc.id)
            assert saved is not None and saved.status == "FAILED"
    finally:
        await engine.dispose()


def test_infer_document_metadata_detects_manual():
    from pathlib import Path

    from scripts.ingest_rag import infer_document_metadata

    assert infer_document_metadata(Path("V98Pro V3-说明书-V1.1.pdf")) == (
        "V98Pro V3-说明书-V1.1",
        "product_guide",
    )
    assert infer_document_metadata(Path("05_vgn_manual.pdf"))[1] == "product_guide"


@pytest.mark.asyncio
async def test_upload_product_guide_with_panels_per_page(tmp_path):
    from unittest.mock import AsyncMock, patch

    import httpx

    from app.core.config import settings
    from app.infra.database import get_session
    from app.main import app as fastapi_app
    from tests.manual_fixtures import make_folded_pdf

    db_file = tmp_path / "kb_upload.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    async def override_get_session():
        async with session_factory() as session:
            yield session

    pdf_bytes = make_folded_pdf(tmp_path / "upload_manual.pdf", panels=4).read_bytes()
    pdf_bytes_2 = make_folded_pdf(tmp_path / "upload_default.pdf", panels=2).read_bytes()

    fastapi_app.dependency_overrides[get_session] = override_get_session
    fastapi_app.state.kb_storage_dir = str(tmp_path / "storage")
    headers = {"X-Internal-Secret": settings.app.internal_secret, "X-Admin-Id": "1"}

    try:
        with patch("app.modules.kb_admin.router._run_kb_ingestion_task", new=AsyncMock()):
            transport = httpx.ASGITransport(app=fastapi_app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                unauth = await client.post(
                    "/internal/cs/admin/kb/documents/upload",
                    files={"file": ("m.pdf", pdf_bytes, "application/pdf")},
                    data={"category": "product_guide", "panels_per_page": "4"},
                )
                assert unauth.status_code == 401

                resp = await client.post(
                    "/internal/cs/admin/kb/documents/upload",
                    headers=headers,
                    files={"file": ("m.pdf", pdf_bytes, "application/pdf")},
                    data={"category": "product_guide", "panels_per_page": "4"},
                )
                assert resp.status_code == 200 and resp.json()["panels_per_page"] == 4

                default_resp = await client.post(
                    "/internal/cs/admin/kb/documents/upload",
                    headers=headers,
                    files={"file": ("d.pdf", pdf_bytes_2, "application/pdf")},
                    data={"category": "product_guide"},
                )
                assert default_resp.status_code == 200 and default_resp.json()["panels_per_page"] == 1

                bad_low = await client.post(
                    "/internal/cs/admin/kb/documents/upload",
                    headers=headers,
                    files={"file": ("bad0.pdf", pdf_bytes, "application/pdf")},
                    data={"category": "product_guide", "panels_per_page": "0"},
                )
                assert bad_low.status_code == 422

                bad_high = await client.post(
                    "/internal/cs/admin/kb/documents/upload",
                    headers=headers,
                    files={"file": ("bad7.pdf", pdf_bytes, "application/pdf")},
                    data={"category": "product_guide", "panels_per_page": "7"},
                )
                assert bad_high.status_code == 422
    finally:
        fastapi_app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_run_ingest_persists_panels_per_page_on_create_and_update(tmp_path):
    from unittest.mock import AsyncMock, MagicMock, patch

    from scripts.ingest_rag import run_ingest
    from tests.manual_fixtures import make_folded_pdf

    db_file = tmp_path / "ingest_cli.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    docs_dir = tmp_path / "docs"
    make_folded_pdf(docs_dir / "V98Pro V3-说明书-V1.1.pdf", panels=4)

    fake_vs = MagicMock()
    fake_pipeline = MagicMock()
    fake_pipeline.ingest_document = AsyncMock(return_value=(None, [1], [1, 2]))

    try:
        with (
            patch("scripts.ingest_rag.init_database", new=AsyncMock()),
            patch("scripts.ingest_rag.close_database", new=AsyncMock()),
            patch("scripts.ingest_rag.AsyncSessionFactory", session_factory),
            patch("scripts.ingest_rag.HybridMilvusVectorStore", return_value=fake_vs),
            patch("scripts.ingest_rag.RAGPipeline", return_value=fake_pipeline),
        ):
            rc1 = await run_ingest(docs_dir=docs_dir, panels_per_page=4, force=True)
            assert rc1 == 0
            async with session_factory() as session:
                doc = await KbDocumentRepository(session).get_by_filename("V98Pro V3-说明书-V1.1.pdf")
                assert doc is not None
                assert doc.category == "product_guide"
                assert doc.panels_per_page == 4

            rc2 = await run_ingest(docs_dir=docs_dir, panels_per_page=2, force=True)
            assert rc2 == 0
            async with session_factory() as session:
                doc2 = await KbDocumentRepository(session).get_by_filename("V98Pro V3-说明书-V1.1.pdf")
                assert doc2 is not None
                assert doc2.panels_per_page == 2
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_retrieve_product_guide_formats_images():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch

    from app.agents.tools import retrieve_product_guide

    parent = SimpleNamespace(
        clause_name="VGN V98Pro V3 说明书",
        section_path=["VGN V98Pro V3 说明书", "02 设置"],
        content="模式开关在键盘左侧",
        metadata_json={"images": [{"url": "http://cdn/a.png", "caption": "键盘俯视图"}]},
    )
    fake = SimpleNamespace(
        retrieve=AsyncMock(
            return_value=[SimpleNamespace(parent=parent, score=0.9, matched_children=[])]
        )
    )
    with patch("app.agents.tools.get_retriever", return_value=fake):
        out = await retrieve_product_guide.ainvoke({"query": "模式开关在哪"})
    assert fake.retrieve.call_args.kwargs["categories"] == ["product_guide"]
    assert "【说明书依据 1】" in out and "章节：VGN V98Pro V3 说明书 > 02 设置" in out
    assert "可附图片（如需附图请原样复制整行）：" in out
    assert "![键盘俯视图](http://cdn/a.png)" in out


@pytest.mark.asyncio
async def test_retrieve_product_guide_without_images_and_empty():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch

    from app.agents.tools import retrieve_product_guide

    parent_no_img = SimpleNamespace(
        clause_name="VGN V98Pro V3 说明书",
        section_path=["VGN V98Pro V3 说明书", "05 电量查询"],
        content="按住 FN + 右Ctrl 查看电量",
        metadata_json={"images": []},
    )
    fake_no_img = SimpleNamespace(
        retrieve=AsyncMock(
            return_value=[SimpleNamespace(parent=parent_no_img, score=0.88, matched_children=[])]
        )
    )
    with patch("app.agents.tools.get_retriever", return_value=fake_no_img):
        out = await retrieve_product_guide.ainvoke({"query": "怎么查电量"})
    assert "【说明书依据 1】" in out
    assert "可附图片" not in out

    fake_empty = SimpleNamespace(retrieve=AsyncMock(return_value=[]))
    with patch("app.agents.tools.get_retriever", return_value=fake_empty):
        empty_out = await retrieve_product_guide.ainvoke({"query": "不存在的功能"})
    assert empty_out.startswith("未在产品说明书中检索到相关内容。")


def test_route_node_routes_product_guide():
    from unittest.mock import patch

    from langchain_core.messages import HumanMessage

    from app.agents.intent_router import router as global_router
    from app.agents.orchestrator import route_node
    from app.agents.schemas import RouteResult

    with patch.object(
        global_router,
        "route",
        return_value=RouteResult(intent="product_guide", reason="说明书问题"),
    ):
        cmd = route_node({"messages": [HumanMessage(content="V98Pro V3 蓝牙怎么连")]})
    assert cmd.goto == "product_guide" and cmd.update["active_workflow"] == "product_guide"


@pytest.mark.asyncio
async def test_customer_graph_has_product_guide_node():
    from app.agents.orchestrator import init_customer_agent
    from app.agents.product_guide_advisor import PRODUCT_GUIDE_SYSTEM_PROMPT

    assert "retrieve_product_guide" in PRODUCT_GUIDE_SYSTEM_PROMPT
    assert "严禁" in PRODUCT_GUIDE_SYSTEM_PROMPT
    assert "Mac" in PRODUCT_GUIDE_SYSTEM_PROMPT
    graph = await init_customer_agent(None, guest_mode=True)
    assert "product_guide" in graph.get_graph().nodes


def test_intent_router_mac_compatibility_prompt_and_model_followup_helper():
    from app.agents.intent_router import SYSTEM_PROMPT, is_product_guide_model_followup

    assert "Mac" in SYSTEM_PROMPT and "product_guide" in SYSTEM_PROMPT
    assert "多轮上下文继承规则" in SYSTEM_PROMPT

    assert is_product_guide_model_followup("V98Pro V3") is True
    assert is_product_guide_model_followup("我的是 V98Pro V3") is True
    assert is_product_guide_model_followup("型号是 S99Pro") is True

    assert is_product_guide_model_followup("V98Pro V3 多少钱") is False
    assert is_product_guide_model_followup("V98Pro V3 有货吗") is False
    assert is_product_guide_model_followup("帮我推荐一款键盘") is False
    assert is_product_guide_model_followup("我要下单 V98Pro V3") is False
    assert is_product_guide_model_followup("这把键盘怎么退货") is False
    assert is_product_guide_model_followup("") is False


def test_route_node_product_guide_multiturn_keeps_guide_and_allows_shopping_switch():
    from unittest.mock import patch

    from langchain_core.messages import AIMessage, HumanMessage

    from app.agents.intent_router import router as global_router
    from app.agents.orchestrator import route_node
    from app.agents.schemas import RouteResult

    captured_contexts: list[str] = []

    def _fake_route(_query: str, context: str) -> RouteResult:
        captured_contexts.append(context)
        return RouteResult(intent="recommend_order", reason="误判为商品咨询")

    # 多轮：上一轮 product_guide 追问型号，本轮仅回复型号名 -> 保持 product_guide
    with patch.object(global_router, "route", side_effect=_fake_route):
        cmd_keep = route_node(
            {
                "active_workflow": "product_guide",
                "messages": [
                    HumanMessage(content="这键盘支持 Mac 吗"),
                    AIMessage(content="请告诉我您的键盘型号，我帮您核对说明书。"),
                    HumanMessage(content="V98Pro V3"),
                ],
            }
        )
    assert cmd_keep.goto == "product_guide"
    assert cmd_keep.update["active_workflow"] == "product_guide"
    assert "上一轮用户提问：这键盘支持 Mac 吗" in captured_contexts[0]

    # 上一轮 product_guide，本轮明确询价/下单 -> 正常切换至 recommend_order
    with patch.object(
        global_router,
        "route",
        return_value=RouteResult(intent="recommend_order", reason="询价"),
    ):
        cmd_price = route_node(
            {
                "active_workflow": "product_guide",
                "messages": [
                    HumanMessage(content="V98Pro V3 支持 Mac 吗"),
                    AIMessage(content="支持，按 FN+S 切换到 Mac 模式。"),
                    HumanMessage(content="V98Pro V3 多少钱有货吗"),
                ],
            }
        )
    assert cmd_price.goto == "recommend_order"
    assert cmd_price.update["active_workflow"] == "recommend_order"


def test_parse_and_merge_realigns_misattached_panel_figures():
    import json

    from app.rag.manual_vision import merge_continuations, parse_vision_response

    payload = {
        "sections": [
            {
                "title": "01 包装清单",
                "subsection": "",
                "body": "1 V98Pro V3键盘*1\n2 USB-A转USB-C 线缆*1\n3 USB-A 接收器*1",
                "questions": ["包装里有什么？"],
                "keys": [],
                "continues_previous": False,
                "figures": [
                    {
                        "bbox": [40, 320, 950, 520],
                        "caption": "键盘俯视图：左侧标注连接模式切换开关（WiFi图标、USB图标、BT图标），右侧标注指示灯区域（1、A、WiFi、BT）；下方标注USB-C接口位置。",
                        "show_to_user": True,
                    },
                    {
                        "bbox": [60, 720, 940, 820],
                        "caption": "键盘侧视图，标注USB-C接口位置。",
                        "show_to_user": True,
                    },
                ],
            },
            {
                "title": "02 设置",
                "subsection": "",
                "body": (
                    "连接模式切换开关:\n• WiFi图标 为2.4G无线模式\n• USB图标 为USB有线模式\n• BT图标 为蓝牙模式\n\n"
                    "指示灯说明：\n• NUM数字键区指示灯\n• Capslock 指示灯\n\nUSB-C接口"
                ),
                "questions": ["模式开关怎么切换？"],
                "keys": [],
                "continues_previous": False,
                "figures": [],
            },
        ]
    }

    parsed = parse_vision_response(json.dumps(payload, ensure_ascii=False), page=1, panel=2)
    assert len(parsed) == 2
    assert parsed[0].title == "01 包装清单" and parsed[0].figures == []
    assert parsed[1].title == "02 设置" and len(parsed[1].figures) == 2

    # 缓存反序列化后直接进 merge_continuations 同样能把错挂图归位到 02 设置
    from app.rag.manual_vision import ManualFigure

    sec01 = _section(
        "01 包装清单",
        body="1 键盘*1\n2 数据线*1",
        figures=[
            ManualFigure(
                (40, 320, 950, 520),
                "键盘俯视图：左侧标注连接模式切换开关（WiFi图标、USB图标、BT图标），右侧标注指示灯区域",
                True,
                1,
                2,
            )
        ],
        page=1,
        panel=2,
    )
    sec02 = _section(
        "02 设置",
        body="连接模式切换开关：WiFi图标为2.4G，USB图标为有线，BT图标为蓝牙；指示灯说明",
        page=1,
        panel=2,
    )
    merged = merge_continuations([sec01, sec02])
    assert merged[0].figures == []
    assert len(merged[1].figures) == 1


def test_merge_continuations_recovers_cross_panel_table_and_preserves_legit_table():
    from app.rag.manual_vision import merge_continuations

    # 场景 A：跨栏续接段（continues_previous=True, title=""）正常并入 08
    table_part1 = "| 组合键 | WIN系统 | 单按 | Mac系统 |\n|---|---|---|---|\n| FN+F1 | 我的电脑 | F1 | 屏幕亮度减弱 |"
    table_part2 = (
        "| 组合键 | 功能说明 |\n|--------|----------|\n"
        "| FN + ESC | 长按3s恢复出厂设置 |\n| FN + A | 切换至Windows系统 |\n| FN + S | 切换至Mac系统 |"
    )
    sec08_a = _section("08 FN+组合键多媒体功能", body=table_part1, keys=["FN+F1"], page=2, panel=1)
    sec08_cont = _section("", body=table_part2, keys=["FN+A", "FN+S"], continues=True, page=2, panel=2)
    sec09_a = _section("09 驱动简介", body="网页驱动/驱动下载：download.vgnlab.com.cn", page=2, panel=2)
    merged_a = merge_continuations([sec08_a, sec08_cont, sec09_a])
    assert len(merged_a) == 2
    assert "FN+F1" in merged_a[0].body and "FN + S" in merged_a[0].body
    assert "FN + S" not in merged_a[1].body

    # 场景 B：兜底修复 VLM 把 08 续接表格错挂到 09 驱动简介末尾
    sec08_b = _section("08 FN+组合键多媒体功能", body="表格如下：", page=2, panel=1)
    sec09_b = _section(
        "09 驱动简介",
        body=f"网页驱动/驱动下载：download.vgnlab.com.cn\n\n1. 在浏览器打开网址\n2. 选择对应型号的驱动\n\n{table_part2}",
        questions=["驱动在哪里下载？", "怎么切换Windows和Mac系统？"],
        keys=["FN+ESC", "FN+A", "FN+S"],
        page=2,
        panel=2,
    )
    merged_b = merge_continuations([sec08_b, sec09_b])
    assert len(merged_b) == 2
    assert merged_b[0].title == "08 FN+组合键多媒体功能"
    assert "FN + S | 切换至Mac系统" in merged_b[0].body
    assert "FN+S" in merged_b[0].keys
    assert "怎么切换Windows和Mac系统？" in merged_b[0].questions
    assert merged_b[1].title == "09 驱动简介"
    assert "download.vgnlab.com.cn" in merged_b[1].body
    assert "FN + S" not in merged_b[1].body
    assert "FN+S" not in merged_b[1].keys
    assert "驱动在哪里下载？" in merged_b[1].questions

    # 场景 C：同栏内 VLM 把 continues_previous=True 误排在新章节之后，仍应前置并归并回上一栏 08
    merged_reordered = merge_continuations([sec08_a, sec09_a, sec08_cont])
    assert len(merged_reordered) == 2
    assert merged_reordered[0].title == "08 FN+组合键多媒体功能"
    assert "FN+F1" in merged_reordered[0].body and "FN + S" in merged_reordered[0].body
    assert merged_reordered[1].title == "09 驱动简介"
    assert "FN + S" not in merged_reordered[1].body

    # 场景 D：下一章节自身合法表格不应被错误剥离
    sec_prev = _section("07 灯光自定义功能", body="按FN+~进入灯光自定义模式。", page=2, panel=1)
    sec_specs = _section(
        "08 参数规格",
        body="基础参数：\n\n| 参数 | 数值 |\n|---|---|\n| 电池容量 | 4000mAh |",
        page=2,
        panel=2,
    )
    merged_c = merge_continuations([sec_prev, sec_specs])
    assert "4000mAh" in merged_c[1].body and "4000mAh" not in merged_c[0].body


def test_decorative_figures_and_slogans_filtered_while_keeping_functional_icons():
    import json

    from app.rag.manual_vision import is_decorative_caption, parse_vision_response

    assert is_decorative_caption("艺术字 'POWER ON GAME ON'，浅绿色手写风格字体，位于页面中部偏下位置。") is True
    assert is_decorative_caption("页脚横条 INSTRUCTIONS") is True
    assert is_decorative_caption("品牌 Logo VGN") is True
    assert is_decorative_caption("FN 键图标") is False
    assert is_decorative_caption("键盘俯视图：左侧标注连接模式切换开关") is False
    assert is_decorative_caption("组合键图示：FN键 + 右Ctrl键用于电量查询") is False

    raw = json.dumps(
        {
            "sections": [
                {
                    "title": "10 常见疑难",
                    "subsection": "",
                    "body": "Q：WIN键无法使用？\n按FN+WIN解锁。\nPOWER ON GAME ON\nINSTRUCTIONS",
                    "questions": ["WIN键锁了怎么办？"],
                    "keys": ["FN+WIN"],
                    "continues_previous": False,
                    "figures": [
                        {
                            "bbox": [200, 600, 700, 800],
                            "caption": "艺术字 'POWER ON GAME ON'，浅绿色手写风格字体，位于页面中部偏下位置。",
                            "show_to_user": False,
                        },
                        {
                            "bbox": [100, 900, 900, 960],
                            "caption": "页脚横条 INSTRUCTIONS",
                            "show_to_user": True,
                        },
                        {
                            "bbox": [100, 200, 400, 350],
                            "caption": "组合键图示：FN + WIN 解锁示意图",
                            "show_to_user": True,
                        },
                    ],
                }
            ]
        },
        ensure_ascii=False,
    )
    [sec] = parse_vision_response(raw, page=2, panel=3)
    assert "POWER ON" not in sec.body and "INSTRUCTIONS" not in sec.body
    assert [f.caption for f in sec.figures] == ["组合键图示：FN + WIN 解锁示意图"]


@pytest.mark.asyncio
async def test_reader_includes_previous_section_title_hint():
    from app.rag.manual_vision import QwenVLManualReader

    client = _fake_openai(['{"sections":[]}'])
    await QwenVLManualReader(client=client, model="qwen3-vl-plus").read_panel(
        _panel(page=2, panel=2, ref="参考文字"),
        doc_title="V98Pro V3",
        previous_section_title="08 FN+组合键多媒体功能",
    )
    user_text = client.chat.completions.create.call_args.kwargs["messages"][1]["content"][0]["text"]
    assert "上一栏末尾章节：08 FN+组合键多媒体功能" in user_text
    assert "continues_previous=true" in user_text


@pytest.mark.asyncio
async def test_reader_retries_when_section_body_omits_table():
    import json

    from app.rag.manual_vision import QwenVLManualReader

    stub_resp = json.dumps(
        {
            "sections": [
                {
                    "title": "08 FN+组合键多媒体功能",
                    "body": "",
                    "keys": ["FN+F1", "FN+F2"],
                    "questions": ["FN+F1是什么功能？"],
                    "continues_previous": False,
                    "figures": [],
                }
            ]
        },
        ensure_ascii=False,
    )
    full_resp = json.dumps(
        {
            "sections": [
                {
                    "title": "08 FN+组合键多媒体功能",
                    "body": "| 组合键 | 功能 |\n|---|---|\n| FN+F1 | 我的电脑 |",
                    "keys": ["FN+F1"],
                    "questions": ["FN+F1是什么功能？"],
                    "continues_previous": False,
                    "figures": [],
                }
            ]
        },
        ensure_ascii=False,
    )
    long_ref = "08 FN+组合键多媒体功能\n" + ("FN+F1 我的电脑 FN+F2 浏览器主页\n" * 6)
    client = _fake_openai([stub_resp, full_resp])
    sections = await QwenVLManualReader(client=client, model="qwen3-vl-plus").read_panel(
        _panel(page=2, panel=1, ref=long_ref),
        doc_title="V98Pro V3",
    )
    assert client.chat.completions.create.call_count == 2
    assert "| FN+F1 | 我的电脑 |" in sections[0].body


def test_parse_drops_spurious_duplicate_continuation_in_same_panel():
    import json

    from app.rag.manual_vision import parse_vision_response

    dup_body = "将模式开关拨动到【USB有线档】档位，插上线缆即可使用。"
    raw = json.dumps(
        {
            "sections": [
                {
                    "title": "",
                    "subsection": "",
                    "body": dup_body,
                    "continues_previous": True,
                    "figures": [],
                },
                {
                    "title": "03 连接模式",
                    "subsection": "USB有线模式",
                    "body": dup_body,
                    "continues_previous": False,
                    "figures": [],
                },
            ]
        },
        ensure_ascii=False,
    )
    parsed = parse_vision_response(raw, page=1, panel=3)
    assert len(parsed) == 1
    assert parsed[0].title == "03 连接模式" and parsed[0].subsection == "USB有线模式"


@pytest.mark.asyncio
async def test_retrieve_product_guide_supplements_related_diagram_parent(tmp_path):
    from unittest.mock import AsyncMock, MagicMock, patch
    from uuid import uuid4

    from app.agents.tools import retrieve_product_guide
    from app.rag.models import ParentChunk
    from app.rag.repository import ParentChunkRepository
    from app.rag.retriever import ParentChunkRetriever, RetrievedParentResult

    db_file = tmp_path / "retriever_img.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    try:
        async with session_factory() as session:
            async with session.begin():
                doc = await KbDocumentRepository(session).create(
                    title="V98Pro V3-说明书-V1.1",
                    category="product_guide",
                    panels_per_page=4,
                    status="INDEXED",
                )
                p_setup = ParentChunk(
                    id=uuid4(),
                    doc_id=doc.id,
                    clause_name=doc.title,
                    category="product_guide",
                    section_path=[doc.title, "02 设置"],
                    content="V98Pro V3-说明书-V1.1 > 02 设置\n连接模式切换开关: WiFi图标为2.4G，USB图标为USB有线模式，BT图标为蓝牙模式",
                    source="m.pdf",
                    filename="m.pdf",
                    page=1,
                    chunk_id="p-setup",
                    chunk_index=1,
                    total_chunks=2,
                    chunk_size=60,
                    metadata_json={
                        "images": [
                            {
                                "url": "http://cdn/kb-assets/doc/s01-f0.png",
                                "caption": "键盘俯视图：左侧标注连接模式切换开关（WiFi图标、USB图标、BT图标）",
                            }
                        ]
                    },
                )
                p_wired = ParentChunk(
                    id=uuid4(),
                    doc_id=doc.id,
                    clause_name=doc.title,
                    category="product_guide",
                    section_path=[doc.title, "03 连接模式", "USB有线模式"],
                    content="V98Pro V3-说明书-V1.1 > 03 连接模式 > USB有线模式\n将模式开关拨动到【USB有线档（⊇图标）】档位即可使用。",
                    source="m.pdf",
                    filename="m.pdf",
                    page=1,
                    chunk_id="p-wired",
                    chunk_index=2,
                    total_chunks=2,
                    chunk_size=60,
                    metadata_json={"images": []},
                )
                ParentChunkRepository(session).add_all([p_setup, p_wired])

        retriever = ParentChunkRetriever(
            MagicMock(),
            query_transformer=MagicMock(),
            reranker=MagicMock(),
            session_factory=session_factory,
        )
        retriever.retrieve = AsyncMock(  # type: ignore[method-assign]
            return_value=[RetrievedParentResult(parent=p_wired, score=0.92)]
        )

        with patch("app.agents.tools.get_retriever", return_value=retriever):
            out = await retrieve_product_guide.ainvoke({"query": "V98Pro V3 有线模式开关拨到哪"})

        assert "03 连接模式 > USB有线模式" in out
        assert "02 设置" in out
        assert "![键盘俯视图：左侧标注连接模式切换开关（WiFi图标、USB图标、BT图标）](http://cdn/kb-assets/doc/s01-f0.png)" in out

        # 若已命中带图父块则不重复回补
        dup = await retriever.find_related_image_parents(
            "V98Pro V3 有线模式开关拨到哪",
            [RetrievedParentResult(parent=p_setup, score=0.95)],
        )
        assert dup == []

        # 非外观/物理位置问题不强行回补插图
        non_visual = await retriever.find_related_image_parents(
            "V98Pro V3 驱动网址是多少",
            [RetrievedParentResult(parent=p_wired, score=0.9)],
        )
        assert non_visual == []
    finally:
        await engine.dispose()
