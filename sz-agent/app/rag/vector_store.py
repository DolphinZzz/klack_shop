from __future__ import annotations

from dataclasses import dataclass
import threading
from typing import Any
from uuid import UUID
import asyncio

from langchain_core.documents import Document
from langchain_openai import OpenAIEmbeddings
from pymilvus import DataType, MilvusClient

from app.core.config import RAGSettings, settings
from app.core.logging import get_logger
from app.rag.sparse import ChineseBM25SparseEncoder

logger = get_logger(__name__)

_OUTPUT_FIELDS = [
    "chunk_id",
    "parent_id",
    "doc_id",
    "product_id",
    "category",
    "clause_name",
    "section_path",
    "source",
    "filename",
    "page",
    "chunk_index",
    "total_chunks",
    "chunk_size",
    "text",
]

_REQUIRED_SCHEMA_FIELDS = frozenset(
    {
        "chunk_id",
        "parent_id",
        "doc_id",
        "product_id",
        "source",
        "filename",
        "page",
        "chunk_index",
        "total_chunks",
        "chunk_size",
        "text",
        "dense",
        "sparse",
    }
)


@dataclass(slots=True)
class RetrievedSubChunk:
    """Milvus 召回的单条子块结构（携带 parent_id 与标准 7 项 metadata）。"""

    chunk_id: str
    parent_id: str
    doc_id: str
    product_id: int | None
    clause_name: str
    category: str
    section_path: list[str]
    text: str
    metadata: dict[str, Any]
    score: float
    channel: str = "hybrid"


def _truncate_utf8(value: str, max_bytes: int) -> str:
    encoded = value.encode("utf-8")
    if len(encoded) <= max_bytes:
        return value
    return encoded[:max_bytes].decode("utf-8", errors="ignore")


def _escape_milvus_str(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _build_filter(
    *,
    product_id: int | None = None,
    categories: list[str] | None = None,
    doc_id: str | None = None,
) -> str:
    clauses: list[str] = []
    if product_id is not None:
        clauses.append(f"product_id == {int(product_id)}")
    if doc_id:
        clauses.append(f'doc_id == "{_escape_milvus_str(str(doc_id))}"')
    if categories:
        cleaned = [c.strip() for c in categories if c and c.strip()]
        if len(cleaned) == 1:
            clauses.append(f'category == "{_escape_milvus_str(cleaned[0])}"')
        elif len(cleaned) > 1:
            quoted = ", ".join(f'"{_escape_milvus_str(c)}"' for c in cleaned)
            clauses.append(f"category in [{quoted}]")
    return " and ".join(clauses)


class DashScopeEmbeddingsWithFallback:
    """封装 DashScope OpenAI 兼容向量客户端，支持 batch 限制与模型名回退。"""

    def __init__(self, rag_settings: RAGSettings) -> None:
        self._settings = rag_settings
        self._active_model = rag_settings.embedding_model
        self._client: OpenAIEmbeddings | None = None
        self._lock = threading.Lock()

    def _make_client(self, model_name: str) -> OpenAIEmbeddings:
        if not self._settings.dashscope_api_key:
            raise ValueError("DASHSCOPE_API_KEY 未配置，无法创建向量模型客户端")
        return OpenAIEmbeddings(
            model=model_name,
            api_key=self._settings.dashscope_api_key,
            base_url=self._settings.dashscope_base_url,
            dimensions=self._settings.embedding_dimensions,
            chunk_size=10,
            model_kwargs={"encoding_format": "float"},
            check_embedding_ctx_length=False,
        )

    def _get_client(self) -> OpenAIEmbeddings:
        with self._lock:
            if self._client is None:
                self._client = self._make_client(self._active_model)
            return self._client

    def _switch_to_fallback(self, exc: Exception) -> OpenAIEmbeddings | None:
        msg = str(exc).lower()
        is_model_err = "model" in msg or "404" in msg or "not found" in msg or "invalid" in msg
        if not is_model_err or self._active_model == "text-embedding-v4":
            return None
        logger.warning(
            "Embedding 模型 %s 不可用，自动回退为 text-embedding-v4: %s",
            self._active_model,
            exc,
        )
        with self._lock:
            self._active_model = "text-embedding-v4"
            self._client = self._make_client("text-embedding-v4")
            return self._client

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        client = self._get_client()
        try:
            return await client.aembed_documents(texts)
        except Exception as exc:
            fallback = self._switch_to_fallback(exc)
            if fallback is None:
                raise
            return await fallback.aembed_documents(texts)

    async def aembed_query(self, text: str) -> list[float]:
        client = self._get_client()
        try:
            return await client.aembed_query(text)
        except Exception as exc:
            fallback = self._switch_to_fallback(exc)
            if fallback is None:
                raise
            return await fallback.aembed_query(text)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        client = self._get_client()
        try:
            return client.embed_documents(texts)
        except Exception as exc:
            fallback = self._switch_to_fallback(exc)
            if fallback is None:
                raise
            return fallback.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        client = self._get_client()
        try:
            return client.embed_query(text)
        except Exception as exc:
            fallback = self._switch_to_fallback(exc)
            if fallback is None:
                raise
            return fallback.embed_query(text)


def build_embeddings(rag_settings: RAGSettings | None = None) -> DashScopeEmbeddingsWithFallback:
    """构建共享向量模型客户端。"""
    return DashScopeEmbeddingsWithFallback(rag_settings or settings.rag)


class HybridMilvusVectorStore:
    """共享 Milvus 混合向量存储，支持稠密向量 + 中文 BM25 稀疏向量写入与检索。"""

    def __init__(
        self,
        *,
        uri: str | None = None,
        token: str | None = None,
        collection_name: str | None = None,
        embeddings: Any | None = None,
        sparse_encoder: ChineseBM25SparseEncoder | None = None,
        dim: int | None = None,
        client: Any | None = None,
    ) -> None:
        self.uri = uri or settings.rag.milvus_uri
        self.token = (token if token is not None else settings.rag.milvus_token).strip()
        self.collection_name = collection_name or settings.rag.milvus_collection
        self.embeddings = embeddings or build_embeddings(settings.rag)
        self.sparse_encoder = sparse_encoder or ChineseBM25SparseEncoder()
        self.dim = dim or settings.rag.embedding_dimensions
        self._client = client
        self._init_lock = threading.RLock()
        self._collection_ready = False

    def _is_cloud_uri(self) -> bool:
        """判断当前 URI 是否指向 Zilliz Cloud 等托管云实例（需使用 AUTOINDEX）。"""
        uri_lower = (self.uri or "").strip().lower()
        return uri_lower.startswith("https://") or "zilliz" in uri_lower

    @property
    def client(self) -> Any:
        if self._client is None:
            with self._init_lock:
                if self._client is None:
                    client_kwargs: dict[str, Any] = {"uri": self.uri}
                    if self.token:
                        client_kwargs["token"] = self.token
                    self._client = MilvusClient(**client_kwargs)
        return self._client

    def ensure_collection(self, *, recreate_if_incompatible: bool = False) -> None:
        """确保目标 Milvus Collection 存在且具备 dense + sparse 双向量 Schema。"""
        with self._init_lock:
            if self._collection_ready:
                return
            client = self.client
            if client.has_collection(self.collection_name):
                desc = client.describe_collection(self.collection_name)
                existing_fields = {f.get("name") for f in desc.get("fields", [])}
                if _REQUIRED_SCHEMA_FIELDS.issubset(existing_fields):
                    client.load_collection(self.collection_name)
                    self._collection_ready = True
                    return
                if not recreate_if_incompatible:
                    raise RuntimeError(
                        f"Milvus 集合 {self.collection_name} 为旧版 Schema ({sorted(existing_fields)})，"
                        "请使用 --recreate-collection 重建混合检索集合。"
                    )
                logger.warning(
                    "检测到旧版 Milvus 集合 %s Schema，正在删除并重建为 dense + sparse 混合索引...",
                    self.collection_name,
                )
                client.drop_collection(self.collection_name)

            schema = client.create_schema(auto_id=False, enable_dynamic_field=False)
            schema.add_field("chunk_id", DataType.VARCHAR, max_length=64, is_primary=True, auto_id=False)
            schema.add_field("parent_id", DataType.VARCHAR, max_length=64)
            schema.add_field("doc_id", DataType.VARCHAR, max_length=64)
            schema.add_field("product_id", DataType.INT64)
            schema.add_field("category", DataType.VARCHAR, max_length=32)
            schema.add_field("clause_name", DataType.VARCHAR, max_length=300)
            schema.add_field("section_path", DataType.VARCHAR, max_length=512)
            schema.add_field("source", DataType.VARCHAR, max_length=512)
            schema.add_field("filename", DataType.VARCHAR, max_length=256)
            schema.add_field("page", DataType.INT32)
            schema.add_field("chunk_index", DataType.INT32)
            schema.add_field("total_chunks", DataType.INT32)
            schema.add_field("chunk_size", DataType.INT32)
            schema.add_field("text", DataType.VARCHAR, max_length=8192)
            schema.add_field("dense", DataType.FLOAT_VECTOR, dim=self.dim)
            schema.add_field("sparse", DataType.SPARSE_FLOAT_VECTOR)

            index_params = client.prepare_index_params()
            if self._is_cloud_uri():
                index_params.add_index(
                    field_name="dense",
                    index_type="AUTOINDEX",
                    metric_type="COSINE",
                )
                index_params.add_index(
                    field_name="sparse",
                    index_type="AUTOINDEX",
                    metric_type="IP",
                )
            else:
                index_params.add_index(
                    field_name="dense",
                    index_type="HNSW",
                    metric_type="COSINE",
                    params={"M": 16, "efConstruction": 200},
                )
                index_params.add_index(
                    field_name="sparse",
                    index_type="SPARSE_INVERTED_INDEX",
                    metric_type="IP",
                    params={"drop_ratio_build": 0.1},
                )
            client.create_collection(
                collection_name=self.collection_name,
                schema=schema,
                index_params=index_params,
            )
            client.load_collection(self.collection_name)
            self._collection_ready = True
            logger.info("Milvus 混合检索集合 %s 创建并加载完成", self.collection_name)

    def delete_by_doc(self, doc_id: str | UUID) -> None:
        if not self.client.has_collection(self.collection_name):
            return
        self.client.delete(
            collection_name=self.collection_name,
            filter=f'doc_id == "{_escape_milvus_str(str(doc_id))}"',
        )

    async def adelete_by_doc(self, doc_id: str | UUID) -> None:
        await asyncio.to_thread(self.delete_by_doc, doc_id)

    def delete_by_product(self, product_id: int) -> None:
        if not self.client.has_collection(self.collection_name):
            return
        self.client.delete(
            collection_name=self.collection_name,
            filter=f"product_id == {int(product_id)}",
        )

    async def adelete_by_product(self, product_id: int) -> None:
        await asyncio.to_thread(self.delete_by_product, product_id)

    async def aadd_documents(
        self,
        documents: list[Document],
        *,
        recreate_if_incompatible: bool = False,
    ) -> list[str]:
        """批量生成稠密 + BM25 稀疏向量并写入 Milvus。"""
        if not documents:
            return []

        await asyncio.to_thread(
            self.ensure_collection,
            recreate_if_incompatible=recreate_if_incompatible,
        )

        texts = [doc.page_content for doc in documents]
        # 稠密向量 (1024维)
        if hasattr(self.embeddings, "aembed_documents"):
            dense_vectors = await self.embeddings.aembed_documents(texts)
        else:
            dense_vectors = await asyncio.to_thread(self.embeddings.embed_documents, texts)

        if len(dense_vectors) != len(documents):
            raise RuntimeError(
                f"稠密向量数量 ({len(dense_vectors)}) 与子块数量 ({len(documents)}) 不一致"
            )

        rows: list[dict[str, Any]] = []
        ids: list[str] = []
        for doc, dense in zip(documents, dense_vectors, strict=True):
            meta = doc.metadata or {}
            chunk_id = str(meta["chunk_id"])
            raw_section_path = meta.get("section_path", [])
            if isinstance(raw_section_path, list):
                section_path_str = " > ".join(str(x) for x in raw_section_path)
            else:
                section_path_str = str(raw_section_path or "")
            raw_product_id = meta.get("product_id")
            product_id_val = int(raw_product_id) if raw_product_id is not None else 0
            # bm25稀疏
            sparse_vec = self.sparse_encoder.encode_document(doc.page_content)

            rows.append(
                {
                    "chunk_id": _truncate_utf8(chunk_id, 64),
                    "parent_id": _truncate_utf8(str(meta["parent_id"]), 64),
                    "doc_id": _truncate_utf8(str(meta["doc_id"]), 64),
                    "product_id": product_id_val,
                    "category": _truncate_utf8(str(meta.get("category") or "mall_policy"), 32),
                    "clause_name": _truncate_utf8(str(meta.get("clause_name") or ""), 300),
                    "section_path": _truncate_utf8(section_path_str, 512),
                    "source": _truncate_utf8(str(meta.get("source") or ""), 512),
                    "filename": _truncate_utf8(str(meta.get("filename") or ""), 256),
                    "page": int(meta.get("page") or 1),
                    "chunk_index": int(meta.get("chunk_index") or 0),
                    "total_chunks": int(meta.get("total_chunks") or len(documents)),
                    "chunk_size": int(meta.get("chunk_size") or len(doc.page_content)),
                    "text": _truncate_utf8(doc.page_content, 8192),
                    "dense": [float(v) for v in dense],
                    "sparse": sparse_vec,
                }
            )
            ids.append(chunk_id)

        def _insert_batches() -> None:
            for start in range(0, len(rows), 64):
                self.client.insert(
                    collection_name=self.collection_name,
                    data=rows[start : start + 64],
                )
            self.client.flush(self.collection_name)

        await asyncio.to_thread(_insert_batches)
        return ids

    def _parse_hits(self, results: list[Any], *, channel: str) -> list[RetrievedSubChunk]:
        raw_hits = results[0] if results else []
        parsed: list[RetrievedSubChunk] = []
        for raw in raw_hits:
            entity = raw.get("entity") if isinstance(raw.get("entity"), dict) else raw
            section_str = str(entity.get("section_path") or "")
            section_list = [seg.strip() for seg in section_str.split(" > ") if seg.strip()]
            raw_pid = entity.get("product_id")
            product_id_val = int(raw_pid) if raw_pid not in (None, 0) else None
            chunk_id = str(entity.get("chunk_id") or raw.get("chunk_id") or "")
            metadata = {
                "source": str(entity.get("source") or ""),
                "filename": str(entity.get("filename") or ""),
                "page": int(entity.get("page") or 1),
                "chunk_id": chunk_id,
                "chunk_index": int(entity.get("chunk_index") or 0),
                "total_chunks": int(entity.get("total_chunks") or 0),
                "chunk_size": int(entity.get("chunk_size") or 0),
            }
            parsed.append(
                RetrievedSubChunk(
                    chunk_id=chunk_id,
                    parent_id=str(entity.get("parent_id") or ""),
                    doc_id=str(entity.get("doc_id") or ""),
                    product_id=product_id_val,
                    clause_name=str(entity.get("clause_name") or ""),
                    category=str(entity.get("category") or ""),
                    section_path=section_list,
                    text=str(entity.get("text") or ""),
                    metadata=metadata,
                    score=float(raw.get("distance", 0.0)),
                    channel=channel,
                )
            )
        return parsed

    def _dense_search_sync(
        self,
        query_vector: list[float],
        *,
        limit: int,
        filter_expr: str,
    ) -> list[RetrievedSubChunk]:
        self.ensure_collection()
        dense_params = {} if self._is_cloud_uri() else {"ef": max(64, limit * 8)}
        kwargs: dict[str, Any] = {
            "collection_name": self.collection_name,
            "data": [[float(v) for v in query_vector]],
            "anns_field": "dense",
            "limit": limit,
            "output_fields": _OUTPUT_FIELDS,
            "search_params": {"metric_type": "COSINE", "params": dense_params},
        }
        if filter_expr:
            kwargs["filter"] = filter_expr
        results = self.client.search(**kwargs)
        return self._parse_hits(results, channel="dense")

    def _sparse_search_sync(
        self,
        sparse_vector: dict[int, float],
        *,
        limit: int,
        filter_expr: str,
    ) -> list[RetrievedSubChunk]:
        self.ensure_collection()
        sparse_params = {} if self._is_cloud_uri() else {"drop_ratio_search": 0.1}
        kwargs: dict[str, Any] = {
            "collection_name": self.collection_name,
            "data": [sparse_vector],
            "anns_field": "sparse",
            "limit": limit,
            "output_fields": _OUTPUT_FIELDS,
            "search_params": {"metric_type": "IP", "params": sparse_params},
        }
        if filter_expr:
            kwargs["filter"] = filter_expr
        results = self.client.search(**kwargs)
        return self._parse_hits(results, channel="sparse")

    async def adense_search(
        self,
        query: str,
        *,
        limit: int = 12,
        product_id: int | None = None,
        categories: list[str] | None = None,
        doc_id: str | None = None,
    ) -> list[RetrievedSubChunk]:
        if not query or not query.strip():
            return []
        if hasattr(self.embeddings, "aembed_query"):
            query_vector = await self.embeddings.aembed_query(query)
        else:
            query_vector = await asyncio.to_thread(self.embeddings.embed_query, query)
        filter_expr = _build_filter(
            product_id=product_id,
            categories=categories,
            doc_id=doc_id,
        )
        return await asyncio.to_thread(
            self._dense_search_sync,
            query_vector,
            limit=limit,
            filter_expr=filter_expr,
        )

    async def asparse_search(
        self,
        query: str,
        *,
        limit: int = 12,
        product_id: int | None = None,
        categories: list[str] | None = None,
        doc_id: str | None = None,
    ) -> list[RetrievedSubChunk]:
        if not query or not query.strip():
            return []
        sparse_vector = self.sparse_encoder.encode_query(query)
        filter_expr = _build_filter(
            product_id=product_id,
            categories=categories,
            doc_id=doc_id,
        )
        return await asyncio.to_thread(
            self._sparse_search_sync,
            sparse_vector,
            limit=limit,
            filter_expr=filter_expr,
        )

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
            self._client = None
