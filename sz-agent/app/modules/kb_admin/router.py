from __future__ import annotations

import asyncio
from collections import defaultdict
import hashlib
from pathlib import Path
import re
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Body,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.infra.database import AsyncSessionFactory, get_session
from app.modules.client_compat.router import verify_internal_secret
from app.modules.kb_admin.schemas import (
    DeleteKbDocumentResponse,
    KbChildChunkResponse,
    KbDocumentChunksResponse,
    KbDocumentMarkdownResponse,
    KbDocumentPageResponse,
    KbDocumentResponse,
    KbParentChunkResponse,
    KbReindexRequest,
    VALID_KB_CATEGORIES,
    VALID_KB_STATUSES,
    compute_total_pages,
)
from app.rag import get_rag_pipeline
from app.rag.repository import (
    ChildChunkRepository,
    KbDocumentRepository,
    ParentChunkRepository,
)

logger = get_logger(__name__)

MAX_KB_PDF_BYTES = 50 * 1024 * 1024
_UNSAFE_FILENAME_CHARS_RE = re.compile(r"[\x00-\x1f\x7f\"'<>|?*:\\/]+")

router = APIRouter(
    prefix="/internal/cs/admin/kb",
    tags=["管理端知识库与切片管理"],
    dependencies=[Depends(verify_internal_secret)],
)


def _sanitize_upload_filename(raw_name: str | None) -> str:
    if not raw_name or not raw_name.strip():
        return "upload.pdf"
    base = raw_name.replace("\\", "/").rsplit("/", 1)[-1].strip()
    cleaned = _UNSAFE_FILENAME_CHARS_RE.sub("_", base).strip(". ")
    if not cleaned:
        return "upload.pdf"
    if not cleaned.lower().endswith(".pdf"):
        cleaned = f"{cleaned}.pdf"
    return cleaned[:180]


def _parse_uuid_or_404(raw_id: str, detail: str = "知识库文档不存在") -> UUID:
    try:
        return UUID(raw_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail) from exc


def _normalize_filter(
    value: str | None,
    allowed: frozenset[str],
    *,
    field_name: str,
    uppercase: bool = False,
) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if uppercase:
        cleaned = cleaned.upper()
    if cleaned not in allowed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"非法的 {field_name} 参数: {value}",
        )
    return cleaned


def _resolve_storage_dir(request: Request) -> Path:
    custom = getattr(request.app.state, "kb_storage_dir", None)
    return Path(custom or settings.rag.kb_storage_dir).resolve()


def _resolve_pipeline(request: Request):
    return getattr(request.app.state, "rag_pipeline", None) or get_rag_pipeline()


async def _run_kb_ingestion_task(
    app: object,
    doc_id: UUID,
    *,
    product_id: int | None = None,
    use_cached_markdown: bool = False,
    skip_optimize: bool = False,
) -> None:
    pipeline = getattr(getattr(app, "state", None), "rag_pipeline", None) or get_rag_pipeline()
    try:
        await pipeline.ingest_document(
            doc_id,
            product_id=product_id,
            use_cached_markdown=use_cached_markdown,
            skip_optimize=skip_optimize,
        )
    except Exception as exc:
        logger.exception("后台知识库解析入库任务失败: doc_id=%s err=%s", doc_id, exc)


@router.get("/documents", response_model=KbDocumentPageResponse)
async def list_kb_documents(
    doc_status: str | None = Query(default=None, alias="status"),
    category: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
) -> KbDocumentPageResponse:
    """分页查询知识库 PDF 文档列表，并汇总每份文档的父块/子块数量。"""
    normalized_status = _normalize_filter(
        doc_status,
        VALID_KB_STATUSES,
        field_name="status",
        uppercase=True,
    )
    normalized_category = _normalize_filter(
        category,
        VALID_KB_CATEGORIES,
        field_name="category",
    )

    repo = KbDocumentRepository(session)
    offset = (page - 1) * limit
    total = await repo.count(status=normalized_status, category=normalized_category)
    rows = await repo.list_paginated(
        status=normalized_status,
        category=normalized_category,
        limit=limit,
        offset=offset,
    )
    counts_map = await repo.get_chunk_counts_by_doc_ids([doc.id for doc in rows])

    items = [
        KbDocumentResponse.from_orm_model(
            doc,
            parent_chunk_count=counts_map.get(doc.id, (0, 0))[0],
            child_chunk_count=counts_map.get(doc.id, (0, 0))[1],
        )
        for doc in rows
    ]
    return KbDocumentPageResponse(
        current=page,
        limit=limit,
        total=total,
        total_page=compute_total_pages(total, limit),
        items=items,
    )


@router.post("/documents/upload", response_model=KbDocumentResponse)
async def upload_kb_document(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    category: str = Form(default="mall_policy"),
    title: str | None = Form(default=None),
    product_id: int | None = Form(default=None),
    panels_per_page: int = Form(default=1, ge=1, le=6),
    admin_id: Annotated[int | None, Header(alias="X-Admin-Id")] = None,
    session: AsyncSession = Depends(get_session),
) -> KbDocumentResponse:
    """上传知识库 PDF 文档并触发后台 MinerU + 父子切分 + Milvus/PostgreSQL 异步入库。"""
    normalized_category = _normalize_filter(
        category,
        VALID_KB_CATEGORIES,
        field_name="category",
    ) or "mall_policy"

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="上传文件不能为空")
    if len(raw_bytes) > MAX_KB_PDF_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="PDF 文件大小不能超过 50MB",
        )
    if not raw_bytes.startswith(b"%PDF"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="仅支持有效的 PDF 格式文件",
        )

    # sha256去除重复pdf
    file_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    repo = KbDocumentRepository(session)
    existing = await repo.get_by_sha256(file_sha256)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"相同内容（SHA-256）的知识库文档已存在：{existing.title} ({existing.id})",
        )

    storage_root = _resolve_storage_dir(request)
    safe_filename = _sanitize_upload_filename(file.filename)
    target_path = storage_root / "pdfs" / f"{uuid4().hex}_{safe_filename}"

    def _write_pdf() -> None:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_bytes(raw_bytes)

    await asyncio.to_thread(_write_pdf)

    resolved_title = (title or "").strip() or Path(safe_filename).stem or "未命名知识文档"
    try:
        doc = await repo.create(
            title=resolved_title[:256],
            category=normalized_category,
            file_name=safe_filename,
            file_path=str(target_path),
            file_sha256=file_sha256,
            file_size=len(raw_bytes),
            mineru_mode=settings.rag.mineru_mode,
            panels_per_page=panels_per_page,
            uploaded_by=admin_id,
            status="PENDING",
        )
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        if target_path.exists():
            await asyncio.to_thread(target_path.unlink, missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="相同内容的知识库文档已存在",
        ) from exc

    background_tasks.add_task(
        _run_kb_ingestion_task,
        request.app,
        doc.id,
        product_id=product_id,
        use_cached_markdown=False,
        skip_optimize=False,
    )
    return KbDocumentResponse.from_orm_model(doc)


@router.post("/documents/{doc_id}/reindex", response_model=KbDocumentResponse)
async def reindex_kb_document(
    doc_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    payload: KbReindexRequest | None = Body(default=None),
    session: AsyncSession = Depends(get_session),
) -> KbDocumentResponse:
    """重新触发指定文档的异步解析、父子切分与向量入库。"""
    did = _parse_uuid_or_404(doc_id)
    repo = KbDocumentRepository(session)
    doc = await repo.get_by_id(did)
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="知识库文档不存在")

    updated = await repo.update_status(doc.id, status="PENDING", error_msg=None)
    assert updated is not None
    await session.commit()

    use_cached = payload.use_cached_markdown if payload is not None else False
    skip_opt = payload.skip_optimize if payload is not None else False
    background_tasks.add_task(
        _run_kb_ingestion_task,
        request.app,
        updated.id,
        use_cached_markdown=use_cached,
        skip_optimize=skip_opt,
    )
    counts = (await repo.get_chunk_counts_by_doc_ids([updated.id])).get(updated.id, (0, 0))
    return KbDocumentResponse.from_orm_model(
        updated,
        parent_chunk_count=counts[0],
        child_chunk_count=counts[1],
    )


@router.delete("/documents/{doc_id}", response_model=DeleteKbDocumentResponse)
async def delete_kb_document(
    doc_id: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> DeleteKbDocumentResponse:
    """同步删除 Milvus 向量、Markdown 缓存、PostgreSQL 父子分块及上传目录内的 PDF 文件。"""
    did = _parse_uuid_or_404(doc_id)
    repo = KbDocumentRepository(session)
    doc = await repo.get_by_id(did)
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="知识库文档不存在")

    file_path_str = doc.file_path
    pipeline = _resolve_pipeline(request)
    deleted = await pipeline.delete_document(doc.id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="知识库文档不存在")

    if file_path_str:
        storage_root = _resolve_storage_dir(request)
        candidate = Path(file_path_str).resolve()
        if candidate.is_relative_to(storage_root) and candidate.is_file():
            await asyncio.to_thread(candidate.unlink, missing_ok=True)

    return DeleteKbDocumentResponse(deleted=True, id=str(doc.id))


@router.get("/documents/{doc_id}/chunks", response_model=KbDocumentChunksResponse)
async def get_kb_document_chunks(
    doc_id: str,
    view: Literal["tree", "parent", "child"] = Query(default="tree"),
    parent_id: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
) -> KbDocumentChunksResponse:
    """查询知识库文档的父块/子块切片详情及完整 7 项 Metadata（供 sz-admin 核对）。"""
    did = _parse_uuid_or_404(doc_id)
    doc_repo = KbDocumentRepository(session)
    doc = await doc_repo.get_by_id(did)
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="知识库文档不存在")

    parent_repo = ParentChunkRepository(session)
    child_repo = ChildChunkRepository(session)

    parent_total = await parent_repo.count_by_doc(did)
    child_total = await child_repo.count_by_doc(did)
    doc_resp = KbDocumentResponse.from_orm_model(
        doc,
        parent_chunk_count=parent_total,
        child_chunk_count=child_total,
    )

    offset = (page - 1) * limit
    if view == "child":
        parsed_parent_id: UUID | None = None
        if parent_id and parent_id.strip():
            parsed_parent_id = _parse_uuid_or_404(parent_id.strip(), "父块不存在")
        children, total = await child_repo.list_by_doc(
            did,
            parent_id=parsed_parent_id,
            keyword=keyword,
            limit=limit,
            offset=offset,
        )
        return KbDocumentChunksResponse(
            document=doc_resp,
            view=view,
            current=page,
            limit=limit,
            total=total,
            total_page=compute_total_pages(total, limit),
            parent_total=parent_total,
            child_total=child_total,
            parent_chunks=[],
            child_chunks=[KbChildChunkResponse.from_orm_model(c) for c in children],
        )

    parents, total = await parent_repo.list_by_doc(
        did,
        keyword=keyword,
        limit=limit,
        offset=offset,
    )
    children_map: dict[UUID, list] = defaultdict(list)
    if view == "tree" and parents:
        all_children = await child_repo.list_by_parent_ids([p.id for p in parents])
        for child in all_children:
            children_map[child.parent_id].append(child)

    return KbDocumentChunksResponse(
        document=doc_resp,
        view=view,
        current=page,
        limit=limit,
        total=total,
        total_page=compute_total_pages(total, limit),
        parent_total=parent_total,
        child_total=child_total,
        parent_chunks=[
            KbParentChunkResponse.from_orm_model(p, children_map.get(p.id, []))
            for p in parents
        ],
        child_chunks=[],
    )


@router.get("/documents/{doc_id}/markdown", response_model=KbDocumentMarkdownResponse)
async def get_kb_document_markdown(
    doc_id: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> KbDocumentMarkdownResponse:
    """获取指定知识库文档解析优化后的 Markdown 文本预览。"""
    did = _parse_uuid_or_404(doc_id)
    doc = await KbDocumentRepository(session).get_by_id(did)
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="知识库文档不存在")

    storage_root = _resolve_storage_dir(request)
    opt_path = storage_root / "markdown" / f"{did}.optimized.md"
    raw_path = storage_root / "markdown" / f"{did}.md"

    if opt_path.is_file():
        return KbDocumentMarkdownResponse(
            doc_id=str(did),
            title=doc.title,
            filename=doc.file_name,
            source_type="optimized",
            markdown=opt_path.read_text(encoding="utf-8"),
        )
    if raw_path.is_file():
        return KbDocumentMarkdownResponse(
            doc_id=str(did),
            title=doc.title,
            filename=doc.file_name,
            source_type="raw",
            markdown=raw_path.read_text(encoding="utf-8"),
        )
    return KbDocumentMarkdownResponse(
        doc_id=str(did),
        title=doc.title,
        filename=doc.file_name,
        source_type="none",
        markdown="",
    )
