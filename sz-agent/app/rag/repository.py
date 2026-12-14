from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.rag.models import ChildChunk, KbDocument, ParentChunk

_UNSET = object()


def _parse_uuid_list(ids: Iterable[str | UUID]) -> list[UUID]:
    parsed: list[UUID] = []
    for raw in ids:
        if isinstance(raw, UUID):
            parsed.append(raw)
        elif isinstance(raw, str) and raw.strip():
            try:
                parsed.append(UUID(raw.strip()))
            except ValueError:
                continue
    return parsed


class KbDocumentRepository:
    """知识库 PDF 文档台账仓储。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, doc_id: UUID | str) -> KbDocument | None:
        did = doc_id if isinstance(doc_id, UUID) else UUID(str(doc_id))
        return await self.session.get(KbDocument, did)

    async def get_by_sha256(self, file_sha256: str) -> KbDocument | None:
        result = await self.session.scalars(
            select(KbDocument).where(KbDocument.file_sha256 == file_sha256)
        )
        return result.first()

    async def get_by_filename(self, file_name: str) -> KbDocument | None:
        result = await self.session.scalars(
            select(KbDocument).where(KbDocument.file_name == file_name)
        )
        return result.first()

    async def create(
        self,
        *,
        title: str,
        category: str,
        file_name: str | None = None,
        file_path: str | None = None,
        file_sha256: str | None = None,
        file_size: int | None = None,
        mineru_mode: str | None = None,
        panels_per_page: int = 1,
        uploaded_by: int | None = None,
        status: str = "PENDING",
    ) -> KbDocument:
        doc = KbDocument(
            title=title,
            category=category,
            file_name=file_name,
            file_path=file_path,
            file_sha256=file_sha256,
            file_size=file_size,
            mineru_mode=mineru_mode,
            panels_per_page=panels_per_page,
            uploaded_by=uploaded_by,
            status=status,
        )
        self.session.add(doc)
        await self.session.flush()
        await self.session.refresh(doc)
        return doc

    async def update_status(
        self,
        doc_id: UUID | str,
        *,
        status: str,
        chunk_count: int | None = None,
        error_msg: str | None | object = _UNSET,
    ) -> KbDocument | None:
        did = doc_id if isinstance(doc_id, UUID) else UUID(str(doc_id))
        values: dict[str, object] = {"status": status}
        if chunk_count is not None:
            values["chunk_count"] = chunk_count
        if error_msg is not _UNSET:
            values["error_msg"] = error_msg

        await self.session.execute(
            update(KbDocument).where(KbDocument.id == did).values(**values)
        )
        await self.session.flush()
        doc = await self.session.get(KbDocument, did)
        if doc is not None:
            await self.session.refresh(doc)
        return doc

    async def delete(self, doc_id: UUID | str) -> bool:
        did = doc_id if isinstance(doc_id, UUID) else UUID(str(doc_id))
        doc = await self.session.get(KbDocument, did)
        if doc is None:
            return False
        await self.session.delete(doc)
        await self.session.flush()
        return True

    async def count(
        self,
        *,
        status: str | None = None,
        category: str | None = None,
    ) -> int:
        stmt = select(func.count(KbDocument.id))
        if status:
            stmt = stmt.where(KbDocument.status == status)
        if category:
            stmt = stmt.where(KbDocument.category == category)
        result = await self.session.scalar(stmt)
        return int(result or 0)

    async def list_paginated(
        self,
        *,
        status: str | None = None,
        category: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[KbDocument]:
        stmt = select(KbDocument)
        if status:
            stmt = stmt.where(KbDocument.status == status)
        if category:
            stmt = stmt.where(KbDocument.category == category)
        stmt = stmt.order_by(KbDocument.created_at.desc()).offset(offset).limit(limit)
        result = await self.session.scalars(stmt)
        return list(result.all())

    async def get_chunk_counts_by_doc_ids(
        self,
        doc_ids: list[UUID],
    ) -> dict[UUID, tuple[int, int]]:
        """批量查询每个文档对应的 (父块数, 子块数)。"""
        if not doc_ids:
            return {}
        parent_rows = await self.session.execute(
            select(ParentChunk.doc_id, func.count(ParentChunk.id))
            .where(ParentChunk.doc_id.in_(doc_ids))
            .group_by(ParentChunk.doc_id)
        )
        child_rows = await self.session.execute(
            select(ChildChunk.doc_id, func.count(ChildChunk.id))
            .where(ChildChunk.doc_id.in_(doc_ids))
            .group_by(ChildChunk.doc_id)
        )
        parent_map = {row[0]: int(row[1]) for row in parent_rows.all()}
        child_map = {row[0]: int(row[1]) for row in child_rows.all()}
        return {
            did: (parent_map.get(did, 0), child_map.get(did, 0))
            for did in doc_ids
        }


class ParentChunkRepository:
    """父块仓储，支持按产品/文档删除旧数据、批量新增、按 ID 回查及分页浏览。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def delete_by_product(self, product_id: int) -> None:
        await self.session.execute(
            delete(ParentChunk).where(ParentChunk.product_id == product_id)
        )

    async def delete_by_doc(self, doc_id: UUID | str) -> None:
        did = doc_id if isinstance(doc_id, UUID) else UUID(str(doc_id))
        await self.session.execute(
            delete(ParentChunk).where(ParentChunk.doc_id == did)
        )

    def add_all(self, parent_chunks: list[ParentChunk]) -> None:
        self.session.add_all(parent_chunks)

    async def query_by_ids(self, ids: Iterable[str | UUID]) -> list[ParentChunk]:
        uuid_ids = _parse_uuid_list(ids)
        if not uuid_ids:
            return []
        result = await self.session.scalars(
            select(ParentChunk).where(ParentChunk.id.in_(uuid_ids))
        )
        return list(result.all())

    async def count_by_doc(self, doc_id: UUID) -> int:
        result = await self.session.scalar(
            select(func.count(ParentChunk.id)).where(ParentChunk.doc_id == doc_id)
        )
        return int(result or 0)

    async def list_by_doc(
        self,
        doc_id: UUID,
        *,
        keyword: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[ParentChunk], int]:
        base = select(ParentChunk).where(ParentChunk.doc_id == doc_id)
        count_stmt = select(func.count(ParentChunk.id)).where(ParentChunk.doc_id == doc_id)
        if keyword and keyword.strip():
            like = f"%{keyword.strip()}%"
            cond = or_(
                ParentChunk.content.ilike(like),
                ParentChunk.clause_name.ilike(like),
                ParentChunk.chunk_id.ilike(like),
            )
            base = base.where(cond)
            count_stmt = count_stmt.where(cond)

        total = int((await self.session.scalar(count_stmt)) or 0)
        rows = await self.session.scalars(
            base.order_by(ParentChunk.chunk_index.asc()).offset(offset).limit(limit)
        )
        return list(rows.all()), total


class ChildChunkRepository:
    """子块台账仓储，与 Milvus 子块向量同步维护，供管理端切片查看与检索核对。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def delete_by_product(self, product_id: int) -> None:
        await self.session.execute(
            delete(ChildChunk).where(ChildChunk.product_id == product_id)
        )

    async def delete_by_doc(self, doc_id: UUID | str) -> None:
        did = doc_id if isinstance(doc_id, UUID) else UUID(str(doc_id))
        await self.session.execute(
            delete(ChildChunk).where(ChildChunk.doc_id == did)
        )

    def add_all(self, child_chunks: list[ChildChunk]) -> None:
        self.session.add_all(child_chunks)

    async def count_by_doc(self, doc_id: UUID) -> int:
        result = await self.session.scalar(
            select(func.count(ChildChunk.id)).where(ChildChunk.doc_id == doc_id)
        )
        return int(result or 0)

    async def list_by_parent_ids(self, parent_ids: list[UUID]) -> list[ChildChunk]:
        if not parent_ids:
            return []
        rows = await self.session.scalars(
            select(ChildChunk)
            .where(ChildChunk.parent_id.in_(parent_ids))
            .order_by(ChildChunk.chunk_index.asc())
        )
        return list(rows.all())

    async def list_by_doc(
        self,
        doc_id: UUID,
        *,
        parent_id: UUID | None = None,
        keyword: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[ChildChunk], int]:
        base = select(ChildChunk).where(ChildChunk.doc_id == doc_id)
        count_stmt = select(func.count(ChildChunk.id)).where(ChildChunk.doc_id == doc_id)
        if parent_id is not None:
            base = base.where(ChildChunk.parent_id == parent_id)
            count_stmt = count_stmt.where(ChildChunk.parent_id == parent_id)
        if keyword and keyword.strip():
            like = f"%{keyword.strip()}%"
            cond = or_(
                ChildChunk.content.ilike(like),
                ChildChunk.chunk_id.ilike(like),
            )
            base = base.where(cond)
            count_stmt = count_stmt.where(cond)

        total = int((await self.session.scalar(count_stmt)) or 0)
        rows = await self.session.scalars(
            base.order_by(ChildChunk.chunk_index.asc()).offset(offset).limit(limit)
        )
        return list(rows.all()), total
