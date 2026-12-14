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
