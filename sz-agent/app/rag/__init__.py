from __future__ import annotations

import threading

from app.rag.asset_store import AssetStore, QiniuAssetStore, build_asset_store
from app.rag.manual_vision import QwenVLManualReader
from app.rag.pipeline import RAGPipeline
from app.rag.retriever import ParentChunkRetriever
from app.rag.vector_store import HybridMilvusVectorStore

_lock = threading.RLock()
_vector_store: HybridMilvusVectorStore | None = None
_rag_pipeline: RAGPipeline | None = None
_retriever: ParentChunkRetriever | None = None


def get_vector_store() -> HybridMilvusVectorStore:
    """获取全局共享的 HybridMilvusVectorStore 单例（懒加载，避免模块导入时连接外部服务）。"""
    global _vector_store
    if _vector_store is None:
        with _lock:
            if _vector_store is None:
                _vector_store = HybridMilvusVectorStore()
    return _vector_store


def get_rag_pipeline() -> RAGPipeline:
    """获取注入共享 VectorStore 的离线知识库构建 Pipeline 单例。"""
    global _rag_pipeline
    if _rag_pipeline is None:
        with _lock:
            if _rag_pipeline is None:
                _rag_pipeline = RAGPipeline(
                    get_vector_store(),
                    manual_reader=QwenVLManualReader(),
                    asset_store=build_asset_store(),
                )
    return _rag_pipeline


def get_retriever() -> ParentChunkRetriever:
    """获取注入共享 VectorStore 的父子混合检索 Retriever 单例。"""
    global _retriever
    if _retriever is None:
        with _lock:
            if _retriever is None:
                _retriever = ParentChunkRetriever(get_vector_store())
    return _retriever


def close_rag() -> None:
    """释放已初始化的 RAG Pipeline 与 Milvus 客户端资源。"""
    global _vector_store, _rag_pipeline, _retriever
    with _lock:
        if _rag_pipeline is not None:
            _rag_pipeline.close()
            _rag_pipeline = None
        if _vector_store is not None:
            _vector_store.close()
            _vector_store = None
        _retriever = None


__all__ = [
    "AssetStore",
    "HybridMilvusVectorStore",
    "ParentChunkRetriever",
    "QiniuAssetStore",
    "RAGPipeline",
    "build_asset_store",
    "close_rag",
    "get_rag_pipeline",
    "get_retriever",
    "get_vector_store",
]
