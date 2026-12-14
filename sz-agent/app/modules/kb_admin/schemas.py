from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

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
