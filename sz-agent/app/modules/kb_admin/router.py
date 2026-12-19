from __future__ import annotations

import asyncio
from collections import defaultdict
import hashlib
from pathlib import Path
import re
import time
from typing import Annotated, Any, Literal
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
from langchain.chat_models import init_chat_model
from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.infra.database import AsyncSessionFactory, get_session
from app.modules.client_compat.router import verify_internal_secret
from app.modules.kb_admin.schemas import (
    DeleteKbDocumentResponse,
    KbChildChunkResponse,
    KbChunkMetadataResponse,
    KbDocumentChunksResponse,
    KbDocumentMarkdownResponse,
    KbDocumentPageResponse,
    KbDocumentResponse,
    KbParentChunkResponse,
    KbReindexRequest,
    KbSearchDebugEffectiveParams,
    KbSearchDebugFinalParent,
    KbSearchDebugGeneratedAnswer,
    KbSearchDebugMatchedChild,
    KbSearchDebugParentImage,
    KbSearchDebugQueryPlan,
    KbSearchDebugRecallHit,
    KbSearchDebugRequest,
    KbSearchDebugRerankItem,
    KbSearchDebugRerankStage,
    KbSearchDebugResponse,
    KbSearchDebugRetrievalProcess,
    KbSearchDebugRrfCandidate,
    KbSearchDebugStageTimings,
    KbSearchDebugSubQueryTrace,
    KbSearchDebugSummary,
    VALID_KB_CATEGORIES,
    VALID_KB_STATUSES,
    compute_total_pages,
)
from app.rag import get_rag_pipeline, get_retriever
from app.rag.repository import (
    ChildChunkRepository,
    KbDocumentRepository,
    ParentChunkRepository,
)

logger = get_logger(__name__)

MAX_KB_PDF_BYTES = 50 * 1024 * 1024
_UNSAFE_FILENAME_CHARS_RE = re.compile(r"[\x00-\x1f\x7f\"'<>|?*:\\/]+")
_HTTP_URL_RE = re.compile(r"^https?://", re.IGNORECASE)
_DEBUG_ANSWER_TIMEOUT_SECONDS = 25.0
_DEBUG_ANSWER_SYSTEM_PROMPT = """
你是咔嗒造物知识库 RAG 检索调试助手。请严格遵循以下规则生成参考回答：
1. 只能依据本次检索到的知识库父块正文与关联插图说明作答，严禁编造任何未在依据中出现的参数、按键组合、价格、政策或结论。
2. 如实结合依据清晰分点作答，必要时可注明参考的章节名称或插图说明。
3. 如果检索到的依据不足以完整回答问题，请明确指出依据中未涵盖的部分，不要自行猜测。
""".strip()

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


def _resolve_retriever(request: Request):
    return getattr(request.app.state, "rag_retriever", None) or get_retriever()


def _extract_parent_images(parent: Any) -> list[KbSearchDebugParentImage]:
    meta = getattr(parent, "metadata_json", None)
    if not isinstance(meta, dict):
        return []
    raw_images = meta.get("images")
    if not isinstance(raw_images, list):
        return []
    images: list[KbSearchDebugParentImage] = []
    for item in raw_images:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if not _HTTP_URL_RE.match(url):
            continue
        caption = str(item.get("caption") or "").strip()
        images.append(KbSearchDebugParentImage(url=url, caption=caption))
    return images


def _extract_llm_content(resp: Any) -> str:
    content = getattr(resp, "content", resp)
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("text"):
                parts.append(str(item["text"]))
        return "\n".join(p.strip() for p in parts if p and p.strip()).strip()
    return str(content or "").strip()


def _map_retrieval_exception(exc: Exception) -> HTTPException:
    """将底层检索异常映射为脱敏 502/503 HTTP 响应，严禁泄露密钥、连接串或堆栈。"""
    if isinstance(exc, SQLAlchemyError):
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="知识库数据库连接异常，请稍后重试",
        )
    mod_name = type(exc).__module__.lower()
    cls_name = type(exc).__name__.lower()
    if "milvus" in mod_name or "milvus" in cls_name:
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="向量检索服务（Milvus）暂时不可用，请检查集合状态或网络连接",
        )
    if (
        isinstance(exc, ValueError)
        and "dashscope" in str(exc).lower()
    ) or any(tok in mod_name for tok in ("openai", "httpx")):
        return HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="向量嵌入模型服务调用失败，请检查模型配置或网络状态",
        )
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="知识库检索服务暂时不可用，请稍后重试",
    )


async def _generate_debug_answer(
    request: Request,
    query: str,
    final_parents: list[KbSearchDebugFinalParent],
) -> KbSearchDebugGeneratedAnswer:
    if not final_parents:
        return KbSearchDebugGeneratedAnswer(
            enabled=True,
            model=None,
            answer=None,
            elapsed_ms=0.0,
            error="未检索到可用依据，已跳过参考回答生成",
        )

    custom_model = getattr(request.app.state, "kb_debug_answer_model", None)
    if custom_model is None:
        if not (settings.llm.api_key or "").strip():
            return KbSearchDebugGeneratedAnswer(
                enabled=True,
                model=None,
                answer=None,
                elapsed_ms=0.0,
                error="未配置 DEEPSEEK_API_KEY，无法生成参考回答",
            )
        model_name = settings.llm.chat_model
        model = init_chat_model(
            model=settings.llm.chat_model,
            model_provider="deepseek",
            api_key=settings.llm.api_key,
            base_url=settings.llm.base_url,
            temperature=0,
        )
    else:
        model = custom_model
        model_name = str(getattr(custom_model, "model_name", None) or settings.llm.chat_model)

    evidence_blocks: list[str] = []
    for item in final_parents:
        section = " > ".join(item.section_path) if item.section_path else "-"
        block_lines = [
            f"【依据 {item.rank}】",
            f"文档：《{item.clause_name}》",
            f"章节：{section}",
            f"页码：第 {item.page} 页",
            f"正文：\n{item.content}",
        ]
        if item.images:
            img_lines = [
                f"- {img.caption or '参考插图'} ({img.url})" for img in item.images
            ]
            block_lines.append("关联插图：\n" + "\n".join(img_lines))
        evidence_blocks.append("\n".join(block_lines))

    prompt_user = (
        f"测试问题：{query}\n\n"
        f"以下是本次 RAG 检索命中的知识库依据（共 {len(final_parents)} 条）：\n\n"
        + "\n\n---\n\n".join(evidence_blocks)
    )

    started = time.perf_counter()
    try:
        resp = await asyncio.wait_for(
            model.ainvoke(
                [
                    SystemMessage(content=_DEBUG_ANSWER_SYSTEM_PROMPT),
                    HumanMessage(content=prompt_user),
                ]
            ),
            timeout=_DEBUG_ANSWER_TIMEOUT_SECONDS,
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
        answer_text = _extract_llm_content(resp)
        if not answer_text:
            return KbSearchDebugGeneratedAnswer(
                enabled=True,
                model=model_name,
                answer=None,
                elapsed_ms=elapsed_ms,
                error="大模型返回空内容，已仅返回检索结果",
            )
        return KbSearchDebugGeneratedAnswer(
            enabled=True,
            model=model_name,
            answer=answer_text,
            elapsed_ms=elapsed_ms,
            error=None,
        )
    except TimeoutError:
        elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
        logger.warning("知识库检索调试参考回答生成超时")
        return KbSearchDebugGeneratedAnswer(
            enabled=True,
            model=model_name,
            answer=None,
            elapsed_ms=elapsed_ms,
            error="大模型生成参考回答超时，已仅返回检索结果",
        )
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
        logger.warning("知识库检索调试参考回答生成失败: %s", type(exc).__name__)
        return KbSearchDebugGeneratedAnswer(
            enabled=True,
            model=model_name,
            answer=None,
            elapsed_ms=elapsed_ms,
            error="大模型生成参考回答失败，已仅返回检索结果",
        )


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


@router.post("/search-debug", response_model=KbSearchDebugResponse)
async def search_debug_kb(
    request: Request,
    payload: KbSearchDebugRequest,
) -> KbSearchDebugResponse:
    """管理端知识库 RAG 混合检索与精排全链路调试接口（纯只读，不落库）。"""
    total_started = time.perf_counter()
    retriever = _resolve_retriever(request)
    try:
        trace = await retriever.retrieve_with_trace(
            payload.query,
            k=payload.top_k,
            fetch_k=payload.fetch_k,
            rerank_top_n=payload.rerank_top_n,
            rerank_min_score=payload.rerank_min_score,
            product_id=payload.product_id,
            categories=payload.categories,
            doc_id=payload.doc_id,
            enable_query_rewrite=payload.enable_query_rewrite,
            enable_hyde=payload.enable_hyde,
            enable_multi_hop=payload.enable_multi_hop,
            enable_rerank=payload.enable_rerank,
            enable_image_backfill=payload.enable_image_backfill,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("知识库 RAG 检索调试执行失败: %s", type(exc).__name__)
        raise _map_retrieval_exception(exc) from exc

    sub_query_traces: list[KbSearchDebugSubQueryTrace] = []
    for sq_trace in trace.sub_query_traces:
        dense_hits = [
            KbSearchDebugRecallHit(
                chunk_id=hit.chunk_id,
                parent_id=hit.parent_id,
                doc_id=hit.doc_id,
                clause_name=hit.clause_name,
                category=hit.category,
                section_path=list(hit.section_path or []),
                page=int((hit.metadata or {}).get("page") or 1),
                chunk_index=int((hit.metadata or {}).get("chunk_index") or 0),
                content=hit.text,
                score=round(float(hit.score), 6),
                rank=idx,
                channel="dense",
            )
            for idx, hit in enumerate(sq_trace.dense_hits, start=1)
        ]
        sparse_hits = [
            KbSearchDebugRecallHit(
                chunk_id=hit.chunk_id,
                parent_id=hit.parent_id,
                doc_id=hit.doc_id,
                clause_name=hit.clause_name,
                category=hit.category,
                section_path=list(hit.section_path or []),
                page=int((hit.metadata or {}).get("page") or 1),
                chunk_index=int((hit.metadata or {}).get("chunk_index") or 0),
                content=hit.text,
                score=round(float(hit.score), 6),
                rank=idx,
                channel="sparse",
            )
            for idx, hit in enumerate(sq_trace.sparse_hits, start=1)
        ]
        sub_query_traces.append(
            KbSearchDebugSubQueryTrace(
                sub_query=sq_trace.sub_query,
                dense_query=sq_trace.dense_query,
                dense_hit_count=len(dense_hits),
                sparse_hit_count=len(sparse_hits),
                dense_hits=dense_hits,
                sparse_hits=sparse_hits,
            )
        )

    rrf_candidates = [
        KbSearchDebugRrfCandidate(
            chunk_id=cand.chunk.chunk_id,
            parent_id=cand.chunk.parent_id,
            doc_id=cand.chunk.doc_id,
            clause_name=cand.chunk.clause_name,
            category=cand.chunk.category,
            section_path=list(cand.chunk.section_path or []),
            page=int((cand.chunk.metadata or {}).get("page") or 1),
            chunk_index=int((cand.chunk.metadata or {}).get("chunk_index") or 0),
            content=cand.chunk.text,
            rrf_score=round(float(cand.rrf_score), 6),
            rrf_rank=cand.rrf_rank,
            dense_rank=cand.dense_rank,
            dense_score=round(float(cand.dense_score), 6) if cand.dense_score is not None else None,
            sparse_rank=cand.sparse_rank,
            sparse_score=round(float(cand.sparse_score), 6) if cand.sparse_score is not None else None,
            in_rerank_window=cand.in_rerank_window,
        )
        for cand in trace.rrf_candidates
    ]

    rerank_items = [
        KbSearchDebugRerankItem(
            chunk_id=item.chunk.chunk_id,
            parent_id=item.chunk.parent_id,
            doc_id=item.chunk.doc_id,
            clause_name=item.chunk.clause_name,
            category=item.chunk.category,
            section_path=list(item.chunk.section_path or []),
            page=int((item.chunk.metadata or {}).get("page") or 1),
            chunk_index=int((item.chunk.metadata or {}).get("chunk_index") or 0),
            content=item.chunk.text,
            rrf_rank=item.rrf_rank,
            rrf_score=round(float(item.rrf_score), 6),
            rerank_rank=item.rerank_rank,
            rerank_score=(
                round(float(item.rerank_score), 6) if item.rerank_score is not None else None
            ),
            rank_delta=item.rank_delta,
            passed_threshold=item.passed_threshold,
            selected_for_parent=item.selected_for_parent,
        )
        for item in trace.rerank_stage.items
    ]

    rerank_stage = KbSearchDebugRerankStage(
        enabled=trace.rerank_stage.enabled,
        model=trace.rerank_stage.model,
        rerank_query=trace.rerank_stage.rerank_query,
        input_count=trace.rerank_stage.input_count,
        returned_count=trace.rerank_stage.returned_count,
        filtered_out_count=trace.rerank_stage.filtered_out_count,
        min_score=trace.rerank_stage.min_score,
        fallback_used=trace.rerank_stage.fallback_used,
        fallback_reason=trace.rerank_stage.fallback_reason,
        elapsed_ms=trace.rerank_stage.elapsed_ms,
        items=rerank_items,
    )

    final_parents: list[KbSearchDebugFinalParent] = []
    for p_trace in trace.final_parents:
        parent = p_trace.parent
        matched_children = [
            KbSearchDebugMatchedChild(
                chunk_id=mc.chunk.chunk_id,
                chunk_index=int((mc.chunk.metadata or {}).get("chunk_index") or 0),
                page=int((mc.chunk.metadata or {}).get("page") or 1),
                content=mc.chunk.text,
                score=round(float(mc.score), 6),
                rrf_rank=mc.rrf_rank,
                rerank_rank=mc.rerank_rank,
            )
            for mc in p_trace.matched_children
        ]
        final_parents.append(
            KbSearchDebugFinalParent(
                rank=p_trace.rank,
                parent_id=str(parent.id),
                doc_id=str(parent.doc_id),
                product_id=parent.product_id,
                clause_name=parent.clause_name,
                category=parent.category,
                section_path=list(parent.section_path or []),
                page=int(parent.page),
                score=round(float(p_trace.score), 6),
                score_source=p_trace.score_source,
                is_image_backfill=p_trace.is_image_backfill,
                content=parent.content,
                images=_extract_parent_images(parent),
                matched_children=matched_children,
                metadata=KbChunkMetadataResponse(**parent.to_metadata()),
            )
        )

    if payload.generate_answer:
        generated_answer = await _generate_debug_answer(request, payload.query, final_parents)
    else:
        generated_answer = KbSearchDebugGeneratedAnswer(
            enabled=False,
            model=None,
            answer=None,
            elapsed_ms=0.0,
            error=None,
        )

    total_ms = round((time.perf_counter() - total_started) * 1000, 1)
    stage_timings = KbSearchDebugStageTimings(
        query_transform=trace.stage_timings_ms.query_transform,
        vector_recall=trace.stage_timings_ms.vector_recall,
        rrf_merge=trace.stage_timings_ms.rrf_merge,
        rerank=trace.stage_timings_ms.rerank,
        parent_fetch=trace.stage_timings_ms.parent_fetch,
        image_backfill=trace.stage_timings_ms.image_backfill,
        answer_generation=generated_answer.elapsed_ms,
        total=total_ms,
    )

    return KbSearchDebugResponse(
        query=payload.query,
        effective_params=KbSearchDebugEffectiveParams(
            categories=trace.effective_categories,
            doc_id=trace.effective_doc_id,
            product_id=trace.effective_product_id,
            top_k=trace.effective_top_k,
            fetch_k=trace.effective_fetch_k,
            rerank_window_size=trace.rerank_window_size,
            rerank_top_n=trace.effective_rerank_top_n,
            rerank_min_score=trace.effective_rerank_min_score,
            enable_query_rewrite=trace.effective_enable_query_rewrite,
            enable_hyde=trace.effective_enable_hyde,
            enable_multi_hop=trace.effective_enable_multi_hop,
            enable_rerank=trace.effective_enable_rerank,
            enable_image_backfill=trace.effective_enable_image_backfill,
            generate_answer=payload.generate_answer,
        ),
        query_plan=KbSearchDebugQueryPlan(
            original_query=payload.query,
            rewritten_query=trace.query_plan.rewritten_query,
            sub_queries=list(trace.query_plan.sub_queries or []),
            hyde_document=trace.query_plan.hyde_document,
            is_multi_hop=trace.query_plan.is_multi_hop,
            fallback_used=trace.query_plan_fallback_used,
            elapsed_ms=trace.query_plan_elapsed_ms,
        ),
        retrieval_process=KbSearchDebugRetrievalProcess(
            sub_query_traces=sub_query_traces,
            rrf_candidates=rrf_candidates,
            rerank_stage=rerank_stage,
            stage_timings_ms=stage_timings,
        ),
        final_parents=final_parents,
        generated_answer=generated_answer,
        summary=KbSearchDebugSummary(
            dense_total_hits=trace.summary.dense_total_hits,
            sparse_total_hits=trace.summary.sparse_total_hits,
            rrf_candidate_count=trace.summary.rrf_candidate_count,
            rerank_input_count=trace.summary.rerank_input_count,
            rerank_passed_count=trace.summary.rerank_passed_count,
            rerank_filtered_count=trace.summary.rerank_filtered_count,
            final_parent_count=trace.summary.final_parent_count,
            image_backfill_count=trace.summary.image_backfill_count,
        ),
    )
