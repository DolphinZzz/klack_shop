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
