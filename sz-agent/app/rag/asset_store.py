from __future__ import annotations

import io
from typing import Any, Protocol

from minio import Minio

from app.core.config import RAGSettings, settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class AssetStore(Protocol):
    """知识库插图对象存储协议。"""

    def put(self, key: str, data: bytes, content_type: str) -> str: ...

    def delete_prefix(self, prefix: str) -> None: ...


class MinioAssetStore:
    """基于 MinIO 的知识库插图存储封装。"""

    def __init__(
        self,
        *,
        endpoint: str,
        access_key: str,
        secret_key: str,
        bucket: str,
        public_base_url: str,
        secure: bool = False,
        client: Any | None = None,
    ) -> None:
        normalized_endpoint = endpoint.strip()
        if normalized_endpoint.startswith("https://"):
            normalized_endpoint = normalized_endpoint[len("https://") :].rstrip("/")
            secure = True
        elif normalized_endpoint.startswith("http://"):
            normalized_endpoint = normalized_endpoint[len("http://") :].rstrip("/")

        self._bucket = bucket.strip()
        self._public_base_url = public_base_url.strip().rstrip("/")
        self._client = (
            client
            if client is not None
            else Minio(
                normalized_endpoint,
                access_key=access_key,
                secret_key=secret_key,
                secure=secure,
            )
        )

    def put(self, key: str, data: bytes, content_type: str) -> str:
        """上传字节对象到 MinIO 并返回公开访问 URL。"""
        clean_key = key.lstrip("/")
        stream = io.BytesIO(data)
        self._client.put_object(
            self._bucket,
            clean_key,
            stream,
            length=len(data),
            content_type=content_type,
        )
        return f"{self._public_base_url}/{clean_key}"

    def delete_prefix(self, prefix: str) -> None:
        """按前缀递归清理 MinIO 中的历史插图对象。"""
        clean_prefix = prefix.lstrip("/")
        objects = self._client.list_objects(
            self._bucket,
            prefix=clean_prefix,
            recursive=True,
        )
        removed = 0
        for obj in objects:
            object_name = getattr(obj, "object_name", None)
            if not object_name:
                continue
            self._client.remove_object(self._bucket, object_name)
            removed += 1
        if removed:
            logger.info("已清理知识库历史插图对象: prefix=%s count=%d", clean_prefix, removed)


def build_asset_store(rag_settings: RAGSettings | None = None) -> AssetStore | None:
    """根据 RAG 配置构造 MinIO 图片存储客户端；未配置 endpoint 时返回 None。"""
    cfg = rag_settings if rag_settings is not None else settings.rag
    endpoint = (cfg.kb_asset_endpoint or "").strip()
    if not endpoint:
        return None
    public_base_url = (cfg.kb_asset_public_base_url or "").strip()
    if not public_base_url:
        scheme = "https" if cfg.kb_asset_secure else "http"
        clean_ep = endpoint.removeprefix("https://").removeprefix("http://").rstrip("/")
        public_base_url = f"{scheme}://{clean_ep}/{cfg.kb_asset_bucket.strip()}"
    return MinioAssetStore(
        endpoint=endpoint,
        access_key=cfg.kb_asset_access_key,
        secret_key=cfg.kb_asset_secret_key,
        bucket=cfg.kb_asset_bucket,
        public_base_url=public_base_url,
        secure=cfg.kb_asset_secure,
    )
