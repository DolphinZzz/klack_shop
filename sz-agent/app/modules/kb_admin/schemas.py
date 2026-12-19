from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.rag.models import ChildChunk, KbDocument, ParentChunk

VALID_KB_CATEGORIES = frozenset({"consumer_law", "mall_policy", "faq", "product_guide"})
VALID_KB_STATUSES = frozenset({"PENDING", "PARSING", "INDEXED", "FAILED"})


def compute_total_pages(total: int, limit: int) -> int:
    if limit <= 0 or total <= 0:
        return 0
    return (total + limit - 1) // limit


class KbChunkMetadataResponse(BaseModel):
    """标准 7 项切片 Metadata 响应模型。"""

    source: str
    filename: str
    page: int
    chunk_id: str
    chunk_index: int
    total_chunks: int
    chunk_size: int


class KbChildChunkResponse(BaseModel):
    """子块分片详情响应模型（对应 Milvus 检索子块）。"""

    id: str
    parent_id: str
    doc_id: str
    product_id: int | None = None
    clause_name: str
    category: str
    section_path: list[str] = Field(default_factory=list)
    content: str
    metadata: KbChunkMetadataResponse
    created_at: datetime

    @classmethod
    def from_orm_model(cls, model: ChildChunk) -> "KbChildChunkResponse":
        return cls(
            id=str(model.id),
            parent_id=str(model.parent_id),
            doc_id=str(model.doc_id),
            product_id=model.product_id,
            clause_name=model.clause_name,
            category=model.category,
            section_path=list(model.section_path or []),
            content=model.content,
            metadata=KbChunkMetadataResponse(**model.to_metadata()),
            created_at=model.created_at,
        )


class KbParentChunkResponse(BaseModel):
    """父块分片详情响应模型（可展开包含所属子块列表）。"""

    id: str
    doc_id: str
    product_id: int | None = None
    clause_name: str
    category: str
    section_path: list[str] = Field(default_factory=list)
    content: str
    child_count: int = 0
    metadata: KbChunkMetadataResponse
    children: list[KbChildChunkResponse] = Field(default_factory=list)
    created_at: datetime

    @classmethod
    def from_orm_model(
        cls,
        model: ParentChunk,
        children: list[ChildChunk] | None = None,
    ) -> "KbParentChunkResponse":
        child_items = [KbChildChunkResponse.from_orm_model(c) for c in (children or [])]
        return cls(
            id=str(model.id),
            doc_id=str(model.doc_id),
            product_id=model.product_id,
            clause_name=model.clause_name,
            category=model.category,
            section_path=list(model.section_path or []),
            content=model.content,
            child_count=len(child_items),
            metadata=KbChunkMetadataResponse(**model.to_metadata()),
            children=child_items,
            created_at=model.created_at,
        )


class KbDocumentResponse(BaseModel):
    """知识库 PDF 文档台账响应模型。"""

    id: str
    title: str
    category: str
    file_name: str | None = None
    file_path: str | None = None
    file_sha256: str | None = None
    file_size: int | None = None
    mineru_mode: str | None = None
    panels_per_page: int = 1
    status: str
    chunk_count: int
    parent_chunk_count: int = 0
    child_chunk_count: int = 0
    error_msg: str | None = None
    uploaded_by: int | None = None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_orm_model(
        cls,
        model: KbDocument,
        *,
        parent_chunk_count: int = 0,
        child_chunk_count: int | None = None,
    ) -> "KbDocumentResponse":
        resolved_child = (
            child_chunk_count if child_chunk_count is not None else int(model.chunk_count or 0)
        )
        return cls(
            id=str(model.id),
            title=model.title,
            category=model.category,
            file_name=model.file_name,
            file_path=model.file_path,
            file_sha256=model.file_sha256,
            file_size=model.file_size,
            mineru_mode=model.mineru_mode,
            panels_per_page=int(model.panels_per_page or 1),
            status=model.status,
            chunk_count=int(model.chunk_count or 0),
            parent_chunk_count=parent_chunk_count,
            child_chunk_count=resolved_child,
            error_msg=model.error_msg,
            uploaded_by=model.uploaded_by,
            created_at=model.created_at,
            updated_at=model.updated_at,
        )


class KbDocumentPageResponse(BaseModel):
    current: int
    limit: int
    total: int
    total_page: int
    items: list[KbDocumentResponse]


class KbDocumentChunksResponse(BaseModel):
    """知识库文档父块/子块与 Metadata 查看响应。"""

    document: KbDocumentResponse
    view: Literal["tree", "parent", "child"]
    current: int
    limit: int
    total: int
    total_page: int
    parent_total: int
    child_total: int
    parent_chunks: list[KbParentChunkResponse] = Field(default_factory=list)
    child_chunks: list[KbChildChunkResponse] = Field(default_factory=list)


class KbDocumentMarkdownResponse(BaseModel):
    doc_id: str
    title: str
    filename: str | None = None
    source_type: Literal["optimized", "raw", "none"]
    markdown: str


class KbReindexRequest(BaseModel):
    use_cached_markdown: bool = False
    skip_optimize: bool = False


class DeleteKbDocumentResponse(BaseModel):
    deleted: bool
    id: str


class KbSearchDebugRequest(BaseModel):
    """管理端知识库 RAG 检索与精排调试请求模型。"""

    query: str
    categories: list[str] | None = None
    doc_id: str | None = None
    product_id: int | None = Field(default=None, ge=1)
    top_k: int = Field(default=4, ge=1, le=20)
    fetch_k: int = Field(default=12, ge=1, le=50)
    rerank_top_n: int | None = Field(default=None, ge=1, le=50)
    rerank_min_score: float | None = Field(default=None, ge=0.0, le=1.0)
    enable_query_rewrite: bool = True
    enable_hyde: bool = True
    enable_multi_hop: bool = True
    enable_rerank: bool = True
    enable_image_backfill: bool = True
    generate_answer: bool = False

    @field_validator("query")
    @classmethod
    def validate_query(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("query 不能为空")
        if len(cleaned) > 500:
            raise ValueError("query 长度不能超过 500 个字符")
        return cleaned

    @field_validator("categories")
    @classmethod
    def validate_categories(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        normalized: list[str] = []
        seen: set[str] = set()
        for raw in value:
            cleaned = (raw or "").strip()
            if not cleaned or cleaned not in VALID_KB_CATEGORIES:
                raise ValueError(f"非法的分类参数: {raw}")
            if cleaned not in seen:
                seen.add(cleaned)
                normalized.append(cleaned)
        return normalized or None

    @field_validator("doc_id")
    @classmethod
    def validate_doc_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        try:
            return str(UUID(cleaned))
        except ValueError as exc:
            raise ValueError("doc_id 必须为合法 UUID 格式") from exc


class KbSearchDebugEffectiveParams(BaseModel):
    categories: list[str] | None = None
    doc_id: str | None = None
    product_id: int | None = None
    top_k: int
    fetch_k: int
    rerank_window_size: int
    rerank_top_n: int
    rerank_min_score: float
    enable_query_rewrite: bool
    enable_hyde: bool
    enable_multi_hop: bool
    enable_rerank: bool
    enable_image_backfill: bool
    generate_answer: bool


class KbSearchDebugQueryPlan(BaseModel):
    original_query: str
    rewritten_query: str
    sub_queries: list[str] = Field(default_factory=list)
    hyde_document: str = ""
    is_multi_hop: bool = False
    fallback_used: bool = False
    elapsed_ms: float = 0.0


class KbSearchDebugRecallHit(BaseModel):
    chunk_id: str
    parent_id: str
    doc_id: str
    clause_name: str
    category: str
    section_path: list[str] = Field(default_factory=list)
    page: int
    chunk_index: int
    content: str
    score: float
    rank: int
    channel: Literal["dense", "sparse"]


class KbSearchDebugSubQueryTrace(BaseModel):
    sub_query: str
    dense_query: str
    dense_hit_count: int
    sparse_hit_count: int
    dense_hits: list[KbSearchDebugRecallHit] = Field(default_factory=list)
    sparse_hits: list[KbSearchDebugRecallHit] = Field(default_factory=list)


class KbSearchDebugRrfCandidate(BaseModel):
    chunk_id: str
    parent_id: str
    doc_id: str
    clause_name: str
    category: str
    section_path: list[str] = Field(default_factory=list)
    page: int
    chunk_index: int
    content: str
    rrf_score: float
    rrf_rank: int
    dense_rank: int | None = None
    dense_score: float | None = None
    sparse_rank: int | None = None
    sparse_score: float | None = None
    in_rerank_window: bool


class KbSearchDebugRerankItem(BaseModel):
    chunk_id: str
    parent_id: str
    doc_id: str
    clause_name: str
    category: str
    section_path: list[str] = Field(default_factory=list)
    page: int
    chunk_index: int
    content: str
    rrf_rank: int
    rrf_score: float
    rerank_rank: int | None = None
    rerank_score: float | None = None
    rank_delta: int | None = None
    passed_threshold: bool
    selected_for_parent: bool


class KbSearchDebugRerankStage(BaseModel):
    enabled: bool
    model: str
    rerank_query: str
    input_count: int
    returned_count: int
    filtered_out_count: int
    min_score: float
    fallback_used: bool
    fallback_reason: str | None = None
    elapsed_ms: float
    items: list[KbSearchDebugRerankItem] = Field(default_factory=list)


class KbSearchDebugStageTimings(BaseModel):
    query_transform: float = 0.0
    vector_recall: float = 0.0
    rrf_merge: float = 0.0
    rerank: float = 0.0
    parent_fetch: float = 0.0
    image_backfill: float = 0.0
    answer_generation: float = 0.0
    total: float = 0.0


class KbSearchDebugRetrievalProcess(BaseModel):
    sub_query_traces: list[KbSearchDebugSubQueryTrace] = Field(default_factory=list)
    rrf_candidates: list[KbSearchDebugRrfCandidate] = Field(default_factory=list)
    rerank_stage: KbSearchDebugRerankStage
    stage_timings_ms: KbSearchDebugStageTimings


class KbSearchDebugParentImage(BaseModel):
    url: str
    caption: str = ""


class KbSearchDebugMatchedChild(BaseModel):
    chunk_id: str
    chunk_index: int
    page: int
    content: str
    score: float
    rrf_rank: int
    rerank_rank: int | None = None


class KbSearchDebugFinalParent(BaseModel):
    rank: int
    parent_id: str
    doc_id: str
    product_id: int | None = None
    clause_name: str
    category: str
    section_path: list[str] = Field(default_factory=list)
    page: int
    score: float
    score_source: Literal["rerank", "rrf", "image_backfill"]
    is_image_backfill: bool = False
    content: str
    images: list[KbSearchDebugParentImage] = Field(default_factory=list)
    matched_children: list[KbSearchDebugMatchedChild] = Field(default_factory=list)
    metadata: KbChunkMetadataResponse


class KbSearchDebugGeneratedAnswer(BaseModel):
    enabled: bool = False
    model: str | None = None
    answer: str | None = None
    elapsed_ms: float = 0.0
    error: str | None = None


class KbSearchDebugSummary(BaseModel):
    dense_total_hits: int = 0
    sparse_total_hits: int = 0
    rrf_candidate_count: int = 0
    rerank_input_count: int = 0
    rerank_passed_count: int = 0
    rerank_filtered_count: int = 0
    final_parent_count: int = 0
    image_backfill_count: int = 0


class KbSearchDebugResponse(BaseModel):
    """管理端知识库 RAG 检索与精排调试响应模型。"""

    query: str
    effective_params: KbSearchDebugEffectiveParams
    query_plan: KbSearchDebugQueryPlan
    retrieval_process: KbSearchDebugRetrievalProcess
    final_parents: list[KbSearchDebugFinalParent] = Field(default_factory=list)
    generated_answer: KbSearchDebugGeneratedAnswer
    summary: KbSearchDebugSummary
