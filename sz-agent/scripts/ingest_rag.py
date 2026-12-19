"""离线 RAG 知识库构建脚本：不依赖 FastAPI 请求，使用独立 Session 上下文解析 PDF 并写入 PostgreSQL 与 Milvus。"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
from pathlib import Path
import re
import sys

from app.core.config import APP_ROOT, settings
from app.core.logging import configure_logging, get_logger
from app.infra.database import AsyncSessionFactory, close_database, init_database
from app.rag.asset_store import build_asset_store
from app.rag.manual_vision import QwenVLManualReader
from app.rag.pipeline import RAGPipeline
from app.rag.repository import KbDocumentRepository, ParentChunkRepository
from app.rag.vector_store import HybridMilvusVectorStore

logger = get_logger(__name__)

_KNOWN_DOCUMENT_META: tuple[tuple[str, str, str], ...] = (
    (
        "consumer_rights_protection_law",
        "中华人民共和国消费者权益保护法",
        "consumer_law",
    ),
    (
        "consumer_rights_implementation_regulations",
        "中华人民共和国消费者权益保护法实施条例",
        "consumer_law",
    ),
    (
        "online_7day_no_reason_return_measures",
        "网络购买商品七日无理由退货暂行办法",
        "consumer_law",
    ),
    (
        "klackcraft_mall_service_policy",
        "咔嗒造物商城发货时效、运费与售后退换货服务规范",
        "mall_policy",
    ),
)


def infer_document_metadata(pdf_path: Path) -> tuple[str, str]:
    clean_title = re.sub(r"^\d+[_-]+", "", pdf_path.stem).replace("_", " ").strip()
    stem_lower = pdf_path.stem.lower()
    if "说明书" in pdf_path.stem or "manual" in stem_lower:
        return clean_title or pdf_path.stem, "product_guide"

    for pattern, title, category in _KNOWN_DOCUMENT_META:
        if pattern in stem_lower:
            return title, category

    if any(token in stem_lower for token in ("policy", "mall", "service")):
        category = "mall_policy"
    elif "faq" in stem_lower:
        category = "faq"
    elif any(token in stem_lower for token in ("product", "guide")):
        category = "product_guide"
    else:
        category = "consumer_law"

    return clean_title or pdf_path.stem, category


async def run_ingest(
    *,
    docs_dir: Path,
    file_filter: str | None = None,
    use_cached_markdown: bool = False,
    skip_optimize: bool = False,
    force: bool = False,
    recreate_collection: bool = False,
    panels_per_page: int | None = None,
) -> int:
    if panels_per_page is not None and not (1 <= panels_per_page <= 6):
        raise ValueError(f"panels_per_page 必须在 1–6 之间，当前值: {panels_per_page}")

    await init_database()

    if not docs_dir.exists():
        logger.error("知识库 PDF 目录不存在: %s", docs_dir)
        return 1

    pdf_files = sorted(
        p for p in docs_dir.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"
    )
    if file_filter:
        pdf_files = [p for p in pdf_files if file_filter in p.name]

    if not pdf_files:
        logger.warning("未在 %s 找到匹配的 PDF 文档", docs_dir)
        return 0

    vector_store = HybridMilvusVectorStore()
    pipeline = RAGPipeline(
        vector_store,
        manual_reader=QwenVLManualReader(),
        asset_store=build_asset_store(),
    )
    failed = 0

    try:
        if recreate_collection:
            await asyncio.to_thread(
                vector_store.ensure_collection,
                recreate_if_incompatible=True,
            )
        for pdf_path in pdf_files:
            raw_bytes = pdf_path.read_bytes()
            file_sha256 = hashlib.sha256(raw_bytes).hexdigest()
            title, category = infer_document_metadata(pdf_path)

            async with AsyncSessionFactory() as session:
                async with session.begin():
                    doc_repo = KbDocumentRepository(session)
                    parent_repo = ParentChunkRepository(session)

                    doc = await doc_repo.get_by_sha256(file_sha256)
                    if doc is None:
                        doc = await doc_repo.get_by_filename(pdf_path.name)
                    if doc is None:
                        doc = await doc_repo.create(
                            title=title,
                            category=category,
                            file_name=pdf_path.name,
                            file_path=str(pdf_path.resolve()),
                            file_sha256=file_sha256,
                            file_size=len(raw_bytes),
                            mineru_mode=settings.rag.mineru_mode,
                            panels_per_page=panels_per_page if panels_per_page is not None else 1,
                            uploaded_by=None,
                            status="PENDING",
                        )
                    else:
                        doc.file_path = str(pdf_path.resolve())
                        doc.file_name = pdf_path.name
                        doc.file_sha256 = file_sha256
                        doc.file_size = len(raw_bytes)
                        if panels_per_page is not None:
                            doc.panels_per_page = panels_per_page
                        await session.flush()

                    existing_parents = await parent_repo.count_by_doc(doc.id)
                    if not force and doc.status == "INDEXED" and existing_parents > 0:
                        logger.info("跳过已入库文档: %s (parents=%d)", pdf_path.name, existing_parents)
                        continue
                    doc_id = doc.id

            logger.info("开始解析与构建知识库: %s (doc_id=%s)", pdf_path.name, doc_id)
            try:
                _, parents, children = await pipeline.ingest_document(
                    doc_id,
                    use_cached_markdown=use_cached_markdown,
                    skip_optimize=skip_optimize,
                    recreate_collection=recreate_collection,
                )
                logger.info(
                    "入库成功: %s -> 父块 %d 个, 子块 %d 个",
                    pdf_path.name,
                    len(parents),
                    len(children),
                )
            except Exception as exc:
                failed += 1
                logger.error("入库失败: %s (%s)", pdf_path.name, exc)
    finally:
        pipeline.close()
        vector_store.close()
        await close_database()

    return 1 if failed > 0 else 0


def main() -> None:
    configure_logging(settings.logging.level)
    parser = argparse.ArgumentParser(description="sz-agent 离线 RAG 知识库解析与入库脚本")
    parser.add_argument(
        "--docs-dir",
        type=Path,
        default=APP_ROOT / settings.rag.knowledge_docs_dir,
        help="PDF 文档所在目录（默认 sz-agent/knowledge_docs）",
    )
    parser.add_argument("--file", type=str, default=None, help="仅处理文件名包含指定字符串的文件")
    parser.add_argument(
        "--use-cached-markdown",
        action="store_true",
        help="优先使用已缓存的原始 Markdown，跳过远程 MinerU 请求",
    )
    parser.add_argument(
        "--skip-optimize",
        action="store_true",
        help="跳过大模型 Markdown 结构优化，仅使用确定性规则整理",
    )
    parser.add_argument("--force", action="store_true", help="强制重新切分入库所有文档")
    parser.add_argument(
        "--recreate-collection",
        action="store_true",
        help="若 Milvus 集合 Schema 不兼容（如旧版单向量集合），自动删除并重建",
    )
    parser.add_argument(
        "--panels-per-page",
        type=int,
        default=None,
        choices=range(1, 7),
        metavar="[1-6]",
        help="产品说明书每页分栏数（1-6，折页说明书按实际横排栏数填写）",
    )
    args = parser.parse_args()

    exit_code = asyncio.run(
        run_ingest(
            docs_dir=args.docs_dir.resolve(),
            file_filter=args.file,
            use_cached_markdown=args.use_cached_markdown,
            skip_optimize=args.skip_optimize,
            force=args.force,
            recreate_collection=args.recreate_collection,
            panels_per_page=args.panels_per_page,
        )
    )
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
