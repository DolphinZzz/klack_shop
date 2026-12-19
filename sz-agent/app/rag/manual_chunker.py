from __future__ import annotations

from uuid import uuid4

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.rag.manual_vision import ManualSection
from app.rag.models import ChildChunk, KbDocument, ParentChunk


def _build_child_record(
    *,
    parent_id,
    doc: KbDocument,
    product_id: int | None,
    section_path: list[str],
    retrieval_text: str,
    source: str,
    filename: str,
    page: int,
) -> tuple[ChildChunk, Document]:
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
        page=page,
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
            "page": page,
            "chunk_id": str(child_id),
            "chunk_index": 0,
            "total_chunks": 0,
            "chunk_size": len(retrieval_text),
        },
    )
    return child_orm, child_lc


def build_manual_chunks(
    sections: list[ManualSection],
    *,
    doc: KbDocument,
    product_id: int | None,
    source: str,
    filename: str,
    figure_urls: dict[tuple[int, int], str],
    child_splitter: RecursiveCharacterTextSplitter,
) -> tuple[list[ParentChunk], list[ChildChunk], list[Document]]:
    """将结构化说明书章节组装为 PostgreSQL 父块与子块以及 Milvus 检索 Document 列表。"""
    if not sections:
        return [], [], []

    total_parents = len(sections)
    parent_chunks: list[ParentChunk] = []
    child_records_tmp: list[tuple[ChildChunk, Document]] = []

    for sec_idx, sec in enumerate(sections):
        section_path = [
            part.strip()
            for part in (doc.title, sec.title, sec.subsection)
            if isinstance(part, str) and part.strip()
        ]
        if not section_path:
            section_path = [doc.title]
        header = " > ".join(section_path)

        body_lines: list[str] = []
        if sec.body and sec.body.strip():
            body_lines.append(sec.body.strip())
        for fig in sec.figures:
            caption = (fig.caption or "").strip()
            if caption:
                body_lines.append(f"【图示】{caption}")
        body_without_header = "\n".join(body_lines).strip()
        parent_content = (
            f"{header}\n{body_without_header}" if body_without_header else header
        )

        images: list[dict[str, str]] = []
        for fig_idx, fig in enumerate(sec.figures):
            if not fig.show_to_user:
                continue
            url = figure_urls.get((sec_idx, fig_idx))
            if not url:
                continue
            images.append({"url": url, "caption": fig.caption})

        page = int(sec.page)
        parent_id = uuid4()
        parent_meta = {
            "source": source,
            "filename": filename,
            "page": page,
            "chunk_id": str(parent_id),
            "chunk_index": sec_idx,
            "total_chunks": total_parents,
            "chunk_size": len(parent_content),
            "images": images,
            "questions": list(sec.questions),
            "keys": list(sec.keys),
            "panel": int(sec.panel),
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
            page=page,
            chunk_id=str(parent_id),
            chunk_index=sec_idx,
            total_chunks=total_parents,
            chunk_size=len(parent_content),
            metadata_json=parent_meta,
        )
        parent_chunks.append(parent)

        # 对去掉上下文前缀后的父块正文进行递归子块切分
        section_children_added = 0
        if body_without_header:
            raw_children = child_splitter.split_documents(
                [Document(page_content=body_without_header, metadata={})]
            )
            if not raw_children:
                raw_children = [Document(page_content=body_without_header, metadata={})]
            for sub_doc in raw_children:
                frag = sub_doc.page_content.strip()
                if not frag:
                    continue
                child_records_tmp.append(
                    _build_child_record(
                        parent_id=parent_id,
                        doc=doc,
                        product_id=product_id,
                        section_path=section_path,
                        retrieval_text=f"{header}\n{frag}",
                        source=source,
                        filename=filename,
                        page=page,
                    )
                )
                section_children_added += 1

        # 额外追加常见问法子块，提升口语化提问召回率
        cleaned_questions = [q.strip() for q in sec.questions if isinstance(q, str) and q.strip()]
        if cleaned_questions:
            faq_text = f"{header}\n常见问法：{'；'.join(cleaned_questions)}"
            child_records_tmp.append(
                _build_child_record(
                    parent_id=parent_id,
                    doc=doc,
                    product_id=product_id,
                    section_path=section_path,
                    retrieval_text=faq_text,
                    source=source,
                    filename=filename,
                    page=page,
                )
            )
            section_children_added += 1

        if section_children_added == 0:
            child_records_tmp.append(
                _build_child_record(
                    parent_id=parent_id,
                    doc=doc,
                    product_id=product_id,
                    section_path=section_path,
                    retrieval_text=header,
                    source=source,
                    filename=filename,
                    page=page,
                )
            )

    total_children = len(child_records_tmp)
    child_orms: list[ChildChunk] = []
    child_docs: list[Document] = []
    for idx, (c_orm, c_doc) in enumerate(child_records_tmp):
        c_orm.chunk_index = idx
        c_orm.total_chunks = total_children
        c_orm.metadata_json = {
            "source": c_orm.source,
            "filename": c_orm.filename,
            "page": int(c_orm.page),
            "chunk_id": c_orm.chunk_id,
            "chunk_index": idx,
            "total_chunks": total_children,
            "chunk_size": c_orm.chunk_size,
        }
        c_doc.metadata["chunk_index"] = idx
        c_doc.metadata["total_chunks"] = total_children
        child_orms.append(c_orm)
        child_docs.append(c_doc)

    return parent_chunks, child_orms, child_docs
