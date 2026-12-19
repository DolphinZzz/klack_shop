from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    ARRAY,
    BigInteger,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import Base, CreateAtMixin, UpdateAtMixin

JSON_VARIANT = JSONB().with_variant(JSON(), "sqlite")
TEXT_ARRAY_VARIANT = ARRAY(Text).with_variant(JSON(), "sqlite")


class KbDocument(Base, CreateAtMixin, UpdateAtMixin):
    """知识库 PDF 文档元数据与入库状态台账。"""

    __tablename__ = "kb_documents"
    __table_args__ = (UniqueConstraint("file_sha256", name="uk_kb_doc_sha256"),)

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    file_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    file_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    file_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    file_size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mineru_mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    panels_per_page: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
    )
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="PENDING",
        server_default=text("'PENDING'"),
    )
    chunk_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    error_msg: Mapped[str | None] = mapped_column(Text, nullable=True)
    uploaded_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    parent_chunks: Mapped[list["ParentChunk"]] = relationship(
        "ParentChunk",
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


Index("idx_kb_doc_status", KbDocument.status)


class _ChunkMetadataMixin:
    """父块与子块共用的 7 项标准切片 Metadata 字段。"""

    source: Mapped[str] = mapped_column(String(512), nullable=False)
    filename: Mapped[str] = mapped_column(String(256), nullable=False)
    page: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    chunk_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_chunks: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    chunk_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSON_VARIANT,
        nullable=False,
        default=dict,
    )

    def to_metadata(self) -> dict[str, Any]:
        """返回标准 7 项切片 metadata 字典。"""
        return {
            "source": self.source,
            "filename": self.filename,
            "page": int(self.page),
            "chunk_id": self.chunk_id,
            "chunk_index": int(self.chunk_index),
            "total_chunks": int(self.total_chunks),
            "chunk_size": int(self.chunk_size),
        }


class ParentChunk(Base, CreateAtMixin, _ChunkMetadataMixin):
    """按章节生成的知识库父块（持久化于 PostgreSQL，切分时即生成 UUID）。"""

    __tablename__ = "parent_chunks"

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
    )
    doc_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("kb_documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    product_id: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
        index=True,
    )
    clause_name: Mapped[str] = mapped_column(String(300), nullable=False)
    category: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="mall_policy",
        index=True,
    )
    section_path: Mapped[list[str]] = mapped_column(
        TEXT_ARRAY_VARIANT,
        nullable=False,
        default=list,
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)

    document: Mapped[KbDocument] = relationship(
        "KbDocument",
        back_populates="parent_chunks",
    )
    children: Mapped[list["ChildChunk"]] = relationship(
        "ChildChunk",
        back_populates="parent",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ChildChunk.chunk_index.asc()",
    )


Index("idx_parent_chunks_doc_order", ParentChunk.doc_id, ParentChunk.chunk_index.asc())


class ChildChunk(Base, CreateAtMixin, _ChunkMetadataMixin):
    """父块内递归切分的子块台账（与 Milvus 向量库同步维护）。"""

    __tablename__ = "child_chunks"

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
    )
    parent_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("parent_chunks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    doc_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("kb_documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    product_id: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
        index=True,
    )
    clause_name: Mapped[str] = mapped_column(String(300), nullable=False)
    category: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="mall_policy",
    )
    section_path: Mapped[list[str]] = mapped_column(
        TEXT_ARRAY_VARIANT,
        nullable=False,
        default=list,
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)

    parent: Mapped[ParentChunk] = relationship(
        "ParentChunk",
        back_populates="children",
    )


Index("idx_child_chunks_doc_order", ChildChunk.doc_id, ChildChunk.chunk_index.asc())
Index("idx_child_chunks_parent_order", ChildChunk.parent_id, ChildChunk.chunk_index.asc())
