from __future__ import annotations

import asyncio
from dataclasses import asdict
import inspect
import json
from pathlib import Path
import re
import shutil
from typing import Any
from uuid import UUID, uuid4

from langchain.chat_models import init_chat_model
from langchain_core.documents import Document
from langchain_text_splitters import (
    MarkdownHeaderTextSplitter,
    RecursiveCharacterTextSplitter,
)

from app.core.config import APP_ROOT, settings
from app.core.logging import get_logger
from app.infra.database import AsyncSessionFactory
from app.rag.asset_store import AssetStore
from app.rag.manual_chunker import build_manual_chunks
from app.rag.manual_pages import crop_figure, render_panels
from app.rag.manual_vision import (
    ManualFigure,
    ManualSection,
    QwenVLManualReader,
    merge_continuations,
)
from app.rag.models import ChildChunk, KbDocument, ParentChunk
from app.rag.parser import MinerUDocumentParser, PdfPageMapper
from app.rag.repository import (
    ChildChunkRepository,
    KbDocumentRepository,
    ParentChunkRepository,
)
from app.rag.vector_store import HybridMilvusVectorStore

logger = get_logger(__name__)

MARKDOWN_OPTIMIZATION_PROMPT = """
下面这份 Markdown 文档是从法规或商城服务条款 PDF 解析得来。请在不改动任何条文、数字、规则内容的前提下，整理为结构清晰的 Markdown：
- 标题等级从 1 级标题（# 文档标题）开始，章/节（如“第一章 总则”、“一、总则与适用范围”）使用二级标题（##），小节使用三级/四级标题（### / ####）。
- 去除目录、孤立页码、页眉页脚等无关噪声。
- 输出结果只包含优化后的 Markdown 正文，不要包含代码块围栏（```）或额外解释。
- 严禁修改、删减或改写任何条文正文。
""".strip()

_CODE_FENCE_RE = re.compile(r"^```(?:markdown|md)?\s*\n|\n```\s*$", re.IGNORECASE)
_CHAPTER_HEADING_RE = re.compile(
    r"^(第[一二三四五六七八九十百千0-9]+章\s+.*|[一二三四五六七八九十]+、\s*.*)$"
)
_NOISE_LINE_RE = re.compile(
    r"^(?:[-—_=~]\s*\d+\s*[-—_=~]"
    r"|第\s*\d+\s*页(?:\s*/\s*共\s*\d+\s*页)?"
    r"|Page\s+\d+(?:\s+of\s+\d+)?"
    r"|\d+\s*/\s*\d+)$",
    re.IGNORECASE,
)


def _deterministic_normalize_markdown(raw_markdown: str, doc_title: str) -> str:
    """确定性 Markdown 结构清理兜底，确保无标题错乱且条文零丢失。"""
    text = raw_markdown.replace("\r\n", "\n").replace("\r", "\n").strip()
    text = _CODE_FENCE_RE.sub("", text).strip()
    lines: list[str] = []
    has_h1 = False

    for line in text.split("\n"):
        stripped = line.strip()
        if _NOISE_LINE_RE.match(stripped):
            continue
        if stripped.startswith("# "):
            has_h1 = True
            lines.append(stripped)
            continue
        if not stripped.startswith("#") and _CHAPTER_HEADING_RE.match(stripped):
            lines.append(f"## {stripped}")
            continue
        lines.append(line)

    normalized = "\n".join(lines).strip()
    if not has_h1 and doc_title:
        normalized = f"# {doc_title}\n\n{normalized}"
    return normalized


def _split_markdown_segments(markdown: str, max_chars: int = 4500) -> list[str]:
    """按二级章节边界切分过长 Markdown，防止大模型优化输出超 token 截断。"""
    if len(markdown) <= max_chars:
        return [markdown]

    parts = re.split(r"(?=\n##\s+)", markdown)
    segments: list[str] = []
    current = ""
    for part in parts:
        if current and len(current) + len(part) > max_chars:
            segments.append(current.strip())
            current = part
        else:
            current += part
    if current.strip():
        segments.append(current.strip())
    return segments or [markdown]


def _relative_source(file_path: str | None, filename: str) -> str:
    if not file_path:
        return filename
    try:
        resolved = Path(file_path).resolve()
        return str(resolved.relative_to(APP_ROOT.resolve()))
    except Exception:
        return file_path


class RAGPipeline:
    """离线知识库构建 Pipeline：接收共享 VectorStore，统一编排解析、优化、父子切分与双库写入。"""

    def __init__(
        self,
        vector_store: HybridMilvusVectorStore,
        *,
        parser: MinerUDocumentParser | None = None,
        optimizer_model: Any | None = None,
        session_factory: Any | None = None,
        storage_dir: str | Path | None = None,
        chunk_size: int | None = None,
        chunk_overlap: int | None = None,
        manual_reader: QwenVLManualReader | None = None,
        asset_store: AssetStore | None = None,
    ) -> None:
        self._vector_store = vector_store
        self._storage_dir = Path(storage_dir or settings.rag.kb_storage_dir)
        self._parser = parser or MinerUDocumentParser(storage_dir=self._storage_dir)
        self._optimizer_model = optimizer_model
        self._session_factory = session_factory or AsyncSessionFactory
        self._manual_reader = manual_reader
        self._asset_store = asset_store

        self._markdown_splitter = MarkdownHeaderTextSplitter(
            headers_to_split_on=[
                ("#", "h1"),
                ("##", "h2"),
                ("###", "h3"),
                ("####", "h4"),
            ],
            strip_headers=True,
        )
        self._child_splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size or settings.rag.chunk_size,
            chunk_overlap=chunk_overlap or settings.rag.chunk_overlap,
            separators=["\n\n", "\n", "。", "；", ";", "，", ","],
            keep_separator="end",
        )

    def _get_optimizer_model(self) -> Any | None:
        if self._optimizer_model is not None:
            return self._optimizer_model
        if not settings.llm.api_key:
            return None
        self._optimizer_model = init_chat_model(
            model=settings.llm.chat_model,
            model_provider="deepseek",
            api_key=settings.llm.api_key,
            base_url=settings.llm.base_url,
            temperature=0,
            max_tokens=8192,
        ).with_config({"tags": ["nostream"]})
        return self._optimizer_model

    async def _optimize_markdown(self, raw_markdown: str, doc_title: str) -> str:
        model = self._get_optimizer_model()
        if model is None:
            return _deterministic_normalize_markdown(raw_markdown, doc_title)

        segments = _split_markdown_segments(raw_markdown, max_chars=4500)
        optimized_segments: list[str] = []

        for idx, segment in enumerate(segments):
            try:
                user_prompt = (
                    f"文档标题参考：{doc_title}\n"
                    f"（第 {idx + 1}/{len(segments)} 段）\n\n{segment}"
                )
                response = await model.ainvoke(
                    [
                        {"role": "system", "content": MARKDOWN_OPTIMIZATION_PROMPT},
                        {"role": "user", "content": user_prompt},
                    ]
                )
                content = (
                    response.content
                    if isinstance(response.content, str)
                    else str(response.content or "")
                )
                content = _CODE_FENCE_RE.sub("", content).strip()
                meta = getattr(response, "response_metadata", {}) or {}
                finish_reason = meta.get("finish_reason") or meta.get("stop_reason")

                if finish_reason == "length" or len(content) < int(len(segment) * 0.7):
                    logger.warning(
                        "Markdown 优化片段 %d/%d 触发截断保护 (finish=%s, len=%d->%d)，回退确定性规范化",
                        idx + 1,
                        len(segments),
                        finish_reason,
                        len(segment),
                        len(content),
                    )
                    optimized_segments.append(
                        _deterministic_normalize_markdown(segment, doc_title if idx == 0 else "")
                    )
                else:
                    optimized_segments.append(content)
            except Exception as exc:
                logger.warning("Markdown LLM 优化异常，回退确定性规范化: %s", exc)
                optimized_segments.append(
                    _deterministic_normalize_markdown(segment, doc_title if idx == 0 else "")
                )

        merged = "\n\n".join(seg for seg in optimized_segments if seg.strip()).strip()
        return _deterministic_normalize_markdown(merged, doc_title)

    def _chunk(
        self,
        markdown: str,
        doc: KbDocument,
        *,
        product_id: int | None = None,
        page_mapper: PdfPageMapper | None = None,
    ) -> tuple[list[ParentChunk], list[ChildChunk], list[Document]]:
        """按章节切分父块并预生成 UUID，再在父块内递归切分子块建立父子关系与完整 Metadata。"""
        sections = self._markdown_splitter.split_text(markdown)
        sections = [sec for sec in sections if sec.page_content and sec.page_content.strip()]
        if not sections:
            sections = [
                Document(
                    page_content=markdown.strip(),
                    metadata={"h1": doc.title},
                )
            ]

        filename = doc.file_name or (Path(doc.file_path).name if doc.file_path else f"{doc.id}.pdf")
        source = _relative_source(doc.file_path, filename)
        total_parents = len(sections)
        total_chars = max(sum(len(s.page_content) for s in sections), 1)

        parent_chunks: list[ParentChunk] = []
        child_records_tmp: list[tuple[ChildChunk, Document]] = []

        running_chars = 0
        hint_page = 1

        for p_idx, section in enumerate(sections):
            section_path = [str(v).strip() for v in section.metadata.values() if str(v).strip()]
            if not section_path:
                section_path = [doc.title]

            parent_content = section.page_content.strip()
            char_ratio = running_chars / total_chars
            parent_page = (
                page_mapper.resolve_page(parent_content, hint_page=hint_page, char_ratio=char_ratio)
                if page_mapper is not None
                else 1
            )
            hint_page = max(hint_page, parent_page)

            parent_id = uuid4()
            parent_meta = {
                "source": source,
                "filename": filename,
                "page": int(parent_page),
                "chunk_id": str(parent_id),
                "chunk_index": p_idx,
                "total_chunks": total_parents,
                "chunk_size": len(parent_content),
            }
            parent = ParentChunk(
                id=parent_id,
                doc_id=doc.id,
                product_id=product_id,
                clause_name=doc.title,
                category=doc.category,
                section_path=section_path,
                content=parent_content,
                source=source,
                filename=filename,
                page=int(parent_page),
                chunk_id=str(parent_id),
                chunk_index=p_idx,
                total_chunks=total_parents,
                chunk_size=len(parent_content),
                metadata_json=parent_meta,
            )
            parent_chunks.append(parent)

            # 在父块内递归切分子块
            raw_children = self._child_splitter.split_documents(
                [Document(page_content=parent_content, metadata={})]
            )
            if not raw_children:
                raw_children = [Document(page_content=parent_content, metadata={})]

            section_header = " > ".join(section_path) + "\n"
            child_hint_page = parent_page
            for sub_doc in raw_children:
                body_text = sub_doc.page_content.strip()
                if not body_text:
                    continue
                retrieval_text = section_header + body_text
                c_page = (
                    page_mapper.resolve_page(
                        body_text,
                        hint_page=child_hint_page,
                        char_ratio=char_ratio,
                    )
                    if page_mapper is not None
                    else parent_page
                )
                child_hint_page = max(child_hint_page, c_page)

                child_id = uuid4()
                child_orm = ChildChunk(
                    id=child_id,
                    parent_id=parent_id,
                    doc_id=doc.id,
                    product_id=product_id,
                    clause_name=doc.title,
                    category=doc.category,
                    section_path=section_path,
                    content=retrieval_text,
                    source=source,
                    filename=filename,
                    page=int(c_page),
                    chunk_id=str(child_id),
                    chunk_index=0,
                    total_chunks=0,
                    chunk_size=len(retrieval_text),
                    metadata_json={},
                )
                child_lc = Document(
                    page_content=retrieval_text,
                    metadata={
                        "parent_id": str(parent_id),
                        "doc_id": str(doc.id),
                        "product_id": product_id,
                        "clause_name": doc.title,
                        "category": doc.category,
                        "section_path": section_path,
                        "source": source,
                        "filename": filename,
                        "page": int(c_page),
                        "chunk_id": str(child_id),
                        "chunk_index": 0,
                        "total_chunks": 0,
                        "chunk_size": len(retrieval_text),
                    },
                )
                child_records_tmp.append((child_orm, child_lc))

            running_chars += len(parent_content)

        total_children = len(child_records_tmp)
        child_orms: list[ChildChunk] = []
        child_docs: list[Document] = []
        for idx, (c_orm, c_doc) in enumerate(child_records_tmp):
            c_orm.chunk_index = idx
            c_orm.total_chunks = total_children
            child_meta = {
                "source": c_orm.source,
                "filename": c_orm.filename,
                "page": int(c_orm.page),
                "chunk_id": c_orm.chunk_id,
                "chunk_index": idx,
                "total_chunks": total_children,
                "chunk_size": c_orm.chunk_size,
            }
            c_orm.metadata_json = child_meta
            c_doc.metadata["chunk_index"] = idx
            c_doc.metadata["total_chunks"] = total_children
            child_orms.append(c_orm)
            child_docs.append(c_doc)

        return parent_chunks, child_orms, child_docs

    def _asset_key_prefix(self) -> str:
        """返回知识库插图对象键根前缀，默认 kb-assets。"""
        raw = getattr(self._asset_store, "key_prefix", None) or settings.rag.kb_asset_key_prefix
        return (str(raw or "").strip().strip("/")) or "kb-assets"

    def manual_cache_dir(self, doc_id: UUID | str) -> Path:
        """返回指定说明书文档的逐栏视觉解析 JSON 缓存目录。"""
        return self._storage_dir / "manual" / str(doc_id)

    def _get_manual_reader(self) -> QwenVLManualReader:
        if self._manual_reader is None:
            self._manual_reader = QwenVLManualReader()
        return self._manual_reader

    @staticmethod
    def _deserialize_cached_sections(raw_items: Any) -> list[ManualSection]:
        if not isinstance(raw_items, list):
            return []
        sections: list[ManualSection] = []
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            figures: list[ManualFigure] = []
            for fig in item.get("figures") or []:
                if not isinstance(fig, dict):
                    continue
                bbox_raw = fig.get("bbox")
                if not isinstance(bbox_raw, (list, tuple)) or len(bbox_raw) != 4:
                    continue
                figures.append(
                    ManualFigure(
                        bbox=(
                            int(bbox_raw[0]),
                            int(bbox_raw[1]),
                            int(bbox_raw[2]),
                            int(bbox_raw[3]),
                        ),
                        caption=str(fig.get("caption") or ""),
                        show_to_user=bool(fig.get("show_to_user", False)),
                        page=int(fig.get("page") or item.get("page") or 1),
                        panel=int(fig.get("panel") or item.get("panel") or 1),
                    )
                )
            sections.append(
                ManualSection(
                    title=str(item.get("title") or ""),
                    subsection=str(item.get("subsection") or ""),
                    body=str(item.get("body") or ""),
                    questions=[str(q) for q in (item.get("questions") or []) if str(q).strip()],
                    keys=[str(k) for k in (item.get("keys") or []) if str(k).strip()],
                    figures=figures,
                    continues_previous=bool(item.get("continues_previous", False)),
                    page=int(item.get("page") or 1),
                    panel=int(item.get("panel") or 1),
                )
            )
        return sections

    @staticmethod
    def _render_review_markdown(
        sections: list[ManualSection],
        figure_urls: dict[tuple[int, int], str],
    ) -> str:
        """将合并后的说明书章节渲染为供管理端人工审核的 Markdown 文本。"""
        blocks: list[str] = []
        for si, sec in enumerate(sections):
            lines: list[str] = []
            if sec.title:
                lines.append(f"## {sec.title}")
            if sec.subsection:
                lines.append(f"### {sec.subsection}")
            if sec.body:
                lines.append(sec.body)
            for fi, fig in enumerate(sec.figures):
                if fig.caption:
                    lines.append(f"> 【图示】{fig.caption}")
                url = figure_urls.get((si, fi))
                if url:
                    lines.append(f"![{fig.caption}]({url})")
            if lines:
                blocks.append("\n".join(lines))
        return "\n\n".join(blocks)

    async def _build_manual_chunks(
        self,
        doc: KbDocument,
        *,
        product_id: int | None,
        use_cache: bool,
    ) -> tuple[list[ParentChunk], list[ChildChunk], list[Document], str]:
        """执行 product_guide 说明书视觉解析链路：切栏 -> Qwen-VL -> 合并 -> 裁图上传 -> 父子分块。"""
        if not doc.file_path:
            raise FileNotFoundError(f"文档 {doc.id} 未配置 file_path")

        pdf_path = Path(doc.file_path)
        dpi = settings.rag.manual_render_dpi
        panels = await asyncio.to_thread(
            render_panels,
            pdf_path,
            int(doc.panels_per_page or 1),
            dpi=dpi,
        )
        panel_map = {(p.page, p.panel): p for p in panels}
        cache_dir = self.manual_cache_dir(doc.id)

        all_sections: list[ManualSection] = []
        previous_section_title = ""
        for panel in panels:
            cache_file = cache_dir / f"p{panel.page}-{panel.panel}.json"
            if use_cache and cache_file.exists():
                raw_json = await asyncio.to_thread(cache_file.read_text, encoding="utf-8")
                panel_sections = self._deserialize_cached_sections(json.loads(raw_json))
            else:
                reader = self._get_manual_reader()
                read_kwargs: dict[str, Any] = {"doc_title": doc.title}
                try:
                    sig = inspect.signature(reader.read_panel)
                    if (
                        "previous_section_title" in sig.parameters
                        or any(
                            p.kind == inspect.Parameter.VAR_KEYWORD
                            for p in sig.parameters.values()
                        )
                    ):
                        read_kwargs["previous_section_title"] = previous_section_title or None
                except (TypeError, ValueError):
                    pass
                panel_sections = await reader.read_panel(panel, **read_kwargs)
                serialized = json.dumps(
                    [asdict(sec) for sec in panel_sections],
                    ensure_ascii=False,
                    indent=2,
                )

                def _write_cache(target: Path = cache_file, content: str = serialized) -> None:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(content, encoding="utf-8")

                await asyncio.to_thread(_write_cache)
            for sec in panel_sections:
                if sec.title and sec.title.strip():
                    previous_section_title = sec.title.strip()
            all_sections.extend(panel_sections)

        merged_sections = merge_continuations(all_sections)

        figure_urls: dict[tuple[int, int], str] = {}
        if self._asset_store is not None and self._asset_store.is_configured:
            key_prefix = self._asset_key_prefix()
            asset_prefix = f"{key_prefix}/{doc.id}/"
            await self._asset_store.delete_prefix(asset_prefix)
            for si, sec in enumerate(merged_sections):
                for fi, fig in enumerate(sec.figures):
                    if not fig.show_to_user:
                        continue
                    fig_panel = panel_map.get((fig.page, fig.panel))
                    if fig_panel is None:
                        continue
                    png_bytes = await asyncio.to_thread(
                        crop_figure,
                        pdf_path,
                        fig_panel,
                        fig.bbox,
                        dpi=dpi,
                    )
                    if png_bytes is None:
                        logger.warning(
                            "说明书插图裁剪被忽略（bbox 无效或过小）: doc=%s section=%d figure=%d bbox=%s",
                            doc.id,
                            si,
                            fi,
                            fig.bbox,
                        )
                        continue
                    key = f"{key_prefix}/{doc.id}/s{si:02d}-f{fi}.png"
                    url = await self._asset_store.put_bytes(
                        key,
                        png_bytes,
                        "image/png",
                    )
                    figure_urls[(si, fi)] = url

        filename = doc.file_name or pdf_path.name or f"{doc.id}.pdf"
        source = _relative_source(doc.file_path, filename)
        parent_chunks, child_orms, child_docs = build_manual_chunks(
            merged_sections,
            doc=doc,
            product_id=product_id,
            source=source,
            filename=filename,
            figure_urls=figure_urls,
            child_splitter=self._child_splitter,
        )
        review_markdown = self._render_review_markdown(merged_sections, figure_urls)
        return parent_chunks, child_orms, child_docs, review_markdown

    async def ingest_document(
        self,
        doc_id: UUID | str,
        *,
        product_id: int | None = None,
        use_cached_markdown: bool = False,
        skip_optimize: bool = False,
        recreate_collection: bool = False,
    ) -> tuple[KbDocument, list[ParentChunk], list[ChildChunk]]:
        """执行单份 PDF 的完整离线构建流程并写入 PostgreSQL 与 Milvus。"""
        did = doc_id if isinstance(doc_id, UUID) else UUID(str(doc_id))

        async with self._session_factory() as session:
            async with session.begin():
                repo = KbDocumentRepository(session)
                doc = await repo.get_by_id(did)
                if doc is None:
                    raise LookupError(f"知识库文档不存在: {did}")
                await repo.update_status(did, status="PARSING", error_msg=None)

        try:
            raw_cache = self._parser.raw_cache_path(did)
            opt_cache = self._parser.optimized_cache_path(did)

            if doc.category == "product_guide":
                (
                    parent_chunks,
                    child_orms,
                    child_docs,
                    review_markdown,
                ) = await self._build_manual_chunks(
                    doc,
                    product_id=product_id,
                    use_cache=use_cached_markdown,
                )
                opt_cache.parent.mkdir(parents=True, exist_ok=True)
                opt_cache.write_text(review_markdown, encoding="utf-8")
            else:
                if use_cached_markdown and raw_cache.exists() and raw_cache.read_text(encoding="utf-8").strip():
                    raw_markdown = raw_cache.read_text(encoding="utf-8")
                else:
                    if not doc.file_path:
                        raise FileNotFoundError(f"文档 {did} 未配置 file_path")
                    # mineru解析pdf
                    raw_markdown = await self._parser.parse_pdf(doc.file_path, doc_id=did)

                if skip_optimize:
                    optimized_markdown = _deterministic_normalize_markdown(raw_markdown, doc.title)
                else:
                    optimized_markdown = await self._optimize_markdown(raw_markdown, doc.title)

                opt_cache.parent.mkdir(parents=True, exist_ok=True)
                opt_cache.write_text(optimized_markdown, encoding="utf-8")

                page_mapper = (
                    await asyncio.to_thread(PdfPageMapper.from_pdf, doc.file_path)
                    if doc.file_path
                    else None
                )

                # 切分子块
                parent_chunks, child_orms, child_docs = self._chunk(
                    optimized_markdown,
                    doc,
                    product_id=product_id,
                    page_mapper=page_mapper,
                )
            if not parent_chunks or not child_docs:
                raise ValueError(f"文档 {did} 切分结果为空")

            # 1. 子块写入 Milvus（先按 doc_id / product_id 清理旧向量）
            await asyncio.to_thread(
                self._vector_store.ensure_collection,
                recreate_if_incompatible=recreate_collection,
            )
            await self._vector_store.adelete_by_doc(did)
            if product_id is not None:
                await self._vector_store.adelete_by_product(product_id)
            await self._vector_store.aadd_documents(
                child_docs,
                recreate_if_incompatible=recreate_collection,
            )

            # 2. 父块与子块台账写入 PostgreSQL（独立 Session 事务）
            async with self._session_factory() as session:
                async with session.begin():
                    parent_repo = ParentChunkRepository(session)
                    child_repo = ChildChunkRepository(session)
                    doc_repo = KbDocumentRepository(session)

                    await parent_repo.delete_by_doc(did)
                    if product_id is not None:
                        await parent_repo.delete_by_product(product_id)
                    parent_repo.add_all(parent_chunks)
                    await session.flush()

                    child_repo.add_all(child_orms)
                    updated_doc = await doc_repo.update_status(
                        did,
                        status="INDEXED",
                        chunk_count=len(child_orms),
                        error_msg=None,
                    )
                    assert updated_doc is not None

            logger.info(
                "知识库构建完成: doc=%s title=%s parents=%d children=%d",
                did,
                doc.title,
                len(parent_chunks),
                len(child_orms),
            )
            return updated_doc, parent_chunks, child_orms
        except Exception as exc:
            logger.exception("知识库文档构建失败: doc=%s", did)
            async with self._session_factory() as session:
                async with session.begin():
                    await KbDocumentRepository(session).update_status(
                        did,
                        status="FAILED",
                        chunk_count=0,
                        error_msg=str(exc)[:4000],
                    )
            raise

    async def delete_document(self, doc_id: UUID | str) -> bool:
        """同步删除 Milvus 子块向量、插图资源、解析缓存及 PostgreSQL 父子分块与文档记录。"""
        did = doc_id if isinstance(doc_id, UUID) else UUID(str(doc_id))
        await self._vector_store.adelete_by_doc(did)

        if self._asset_store is not None and self._asset_store.is_configured:
            await self._asset_store.delete_prefix(f"{self._asset_key_prefix()}/{did}/")

        for cache_path in (
            self._parser.raw_cache_path(did),
            self._parser.optimized_cache_path(did),
        ):
            if cache_path.exists():
                cache_path.unlink(missing_ok=True)

        manual_dir = self.manual_cache_dir(did)
        if manual_dir.exists():
            await asyncio.to_thread(shutil.rmtree, manual_dir, True)

        async with self._session_factory() as session:
            async with session.begin():
                await ParentChunkRepository(session).delete_by_doc(did)
                return await KbDocumentRepository(session).delete(did)

    def close(self) -> None:
        self._parser.close()
