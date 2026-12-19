from __future__ import annotations

import asyncio
from collections.abc import Callable
import threading
from typing import Any, Protocol

from qiniu import Auth, BucketManager, build_batch_delete, put_data as qiniu_put_data

from app.core.config import RAGSettings, settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_UPLOAD_TOKEN_EXPIRES_SECONDS = 3600
_LIST_PAGE_LIMIT = 1000
_BATCH_DELETE_LIMIT = 1000
_QINIU_CODE_NOT_FOUND = 612


def normalize_public_base_url(raw_url: str, *, default_scheme: str = "https") -> str:
    """规范化外链访问域名：保留显式 http/https 协议，裸域名按 default_scheme 补齐，并去除末尾斜杠。"""
    url = (raw_url or "").strip()
    if not url:
        return ""

    lower = url.lower()
    if lower.startswith("http://"):
        rest = url[7:].strip("/")
        return f"http://{rest}" if rest else ""
    if lower.startswith("https://"):
        rest = url[8:].strip("/")
        return f"https://{rest}" if rest else ""

    scheme = (default_scheme or "https").strip().lower().rstrip(":/")
    if scheme not in ("http", "https"):
        scheme = "https"
    rest = url.lstrip("/").rstrip("/")
    return f"{scheme}://{rest}" if rest else ""


class AssetStore(Protocol):
    """知识库插图对象存储协议。"""

    @property
    def is_configured(self) -> bool: ...

    async def put_bytes(
        self,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> str: ...

    async def delete_prefix(self, prefix: str) -> int: ...


class QiniuAssetStore:
    """基于七牛云 OSS（Qiniu Kodo）的知识库插图存储封装。"""

    def __init__(
        self,
        *,
        access_key: str,
        secret_key: str,
        bucket: str,
        public_base_url: str,
        default_scheme: str = "https",
        key_prefix: str = "kb-assets",
        auth: Any | None = None,
        bucket_manager: Any | None = None,
        put_data_fn: Callable[..., tuple[Any, Any]] | None = None,
    ) -> None:
        self._access_key = (access_key or "").strip()
        self._secret_key = (secret_key or "").strip()
        self._bucket = (bucket or "").strip()
        self._public_base_url = normalize_public_base_url(
            public_base_url,
            default_scheme=default_scheme,
        )
        self._key_prefix = (key_prefix or "kb-assets").strip().strip("/") or "kb-assets"
        self._auth = auth
        self._bucket_manager = bucket_manager
        self._put_data_fn = put_data_fn if put_data_fn is not None else qiniu_put_data
        self._lock = threading.Lock()

    @property
    def is_configured(self) -> bool:
        """仅当 AK、SK、Bucket、外链域名均配置完整时返回 True。"""
        return bool(
            self._access_key
            and self._secret_key
            and self._bucket
            and self._public_base_url
        )

    @property
    def bucket(self) -> str:
        return self._bucket

    @property
    def public_base_url(self) -> str:
        return self._public_base_url

    @property
    def key_prefix(self) -> str:
        return self._key_prefix

    def __repr__(self) -> str:
        return (
            f"QiniuAssetStore(bucket={self._bucket!r}, "
            f"public_base_url={self._public_base_url!r}, "
            f"configured={self.is_configured})"
        )

    def _sanitize_error(self, message: str) -> str:
        text = message or ""
        if self._secret_key:
            text = text.replace(self._secret_key, "[REDACTED]")
        if self._access_key:
            text = text.replace(self._access_key, "[REDACTED]")
        return text

    def _get_auth(self) -> Any:
        if self._auth is None:
            with self._lock:
                if self._auth is None:
                    self._auth = Auth(self._access_key, self._secret_key)
        return self._auth

    def _get_bucket_manager(self) -> Any:
        if self._bucket_manager is None:
            with self._lock:
                if self._bucket_manager is None:
                    self._bucket_manager = BucketManager(self._get_auth())
        return self._bucket_manager

    def _put_bytes_sync(self, clean_key: str, data: bytes, content_type: str) -> str:
        auth = self._get_auth()
        # 传入目标 key 生成覆写上传凭证（scope = "<bucket>:<key>"），避免重索引时触发 614 file exists
        token = auth.upload_token(
            self._bucket,
            key=clean_key,
            expires=_UPLOAD_TOKEN_EXPIRES_SECONDS,
        )
        ret, info = self._put_data_fn(
            token,
            clean_key,
            data,
            mime_type=content_type,
        )
        status_code = getattr(info, "status_code", None)
        if ret is None or status_code != 200:
            err_msg = self._sanitize_error(
                str(getattr(info, "error", None) or getattr(info, "exception", None) or "unknown error")
            )
            req_id = self._sanitize_error(str(getattr(info, "req_id", None) or ""))
            raise RuntimeError(
                f"七牛云对象上传失败: bucket={self._bucket}, key={clean_key}, "
                f"status={status_code}, req_id={req_id}, error={err_msg}"
            )
        return f"{self._public_base_url}/{clean_key}"

    async def put_bytes(
        self,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> str:
        """异步上传字节对象到七牛云 OSS（覆写同名 key）并返回公开访问 URL。"""
        if not self.is_configured:
            raise RuntimeError("七牛云 OSS 未完成配置，无法上传知识库插图对象")
        clean_key = (key or "").strip().lstrip("/")
        if not clean_key:
            raise ValueError("上传对象键 key 不能为空")
        return await asyncio.to_thread(self._put_bytes_sync, clean_key, data, content_type)

    def _delete_prefix_sync(self, clean_prefix: str) -> int:
        manager = self._get_bucket_manager()
        keys: list[str] = []
        marker: str | None = None

        while True:
            ret, eof, info = manager.list(
                self._bucket,
                prefix=clean_prefix,
                marker=marker,
                limit=_LIST_PAGE_LIMIT,
            )
            status_code = getattr(info, "status_code", None)
            if ret is None or status_code != 200:
                err_msg = self._sanitize_error(
                    str(getattr(info, "error", None) or getattr(info, "exception", None) or "unknown error")
                )
                raise RuntimeError(
                    f"七牛云列举对象失败: bucket={self._bucket}, prefix={clean_prefix}, "
                    f"status={status_code}, error={err_msg}"
                )

            items = ret.get("items") or []
            for item in items:
                obj_key = item.get("key") if isinstance(item, dict) else None
                if obj_key:
                    keys.append(obj_key)

            next_marker = ret.get("marker") or None
            if eof or not next_marker or next_marker == marker:
                break
            marker = next_marker

        if not keys:
            return 0

        deleted = 0
        failures: list[str] = []
        for start in range(0, len(keys), _BATCH_DELETE_LIMIT):
            batch_keys = keys[start : start + _BATCH_DELETE_LIMIT]
            ops = build_batch_delete(self._bucket, batch_keys)
            ret, info = manager.batch(ops)
            status_code = getattr(info, "status_code", None)
            if status_code not in (200, 298) or not isinstance(ret, list):
                err_msg = self._sanitize_error(
                    str(getattr(info, "error", None) or getattr(info, "exception", None) or "unknown error")
                )
                raise RuntimeError(
                    f"七牛云批量删除失败: bucket={self._bucket}, prefix={clean_prefix}, "
                    f"status={status_code}, error={err_msg}"
                )
            if len(ret) != len(batch_keys):
                raise RuntimeError(
                    f"七牛云批量删除返回条目数不匹配: bucket={self._bucket}, "
                    f"expected={len(batch_keys)}, actual={len(ret)}"
                )

            for obj_key, item in zip(batch_keys, ret):
                code = item.get("code") if isinstance(item, dict) else None
                if code == 200:
                    deleted += 1
                elif code == _QINIU_CODE_NOT_FOUND:
                    logger.debug(
                        "七牛云对象已不存在，按幂等成功跳过: bucket=%s key=%s",
                        self._bucket,
                        obj_key,
                    )
                else:
                    raw_err = (
                        item.get("data", {}).get("error")
                        if isinstance(item, dict) and isinstance(item.get("data"), dict)
                        else item
                    )
                    failures.append(
                        f"{obj_key}(code={code}, err={self._sanitize_error(str(raw_err))})"
                    )

        if failures:
            logger.error(
                "七牛云批量删除存在失败项: bucket=%s prefix=%s failed_count=%d samples=%s",
                self._bucket,
                clean_prefix,
                len(failures),
                "; ".join(failures[:5]),
            )
            raise RuntimeError(
                f"七牛云批量删除存在 {len(failures)} 项失败: {'; '.join(failures[:5])}"
            )

        if deleted:
            logger.info(
                "已清理七牛云知识库历史插图对象: bucket=%s prefix=%s count=%d",
                self._bucket,
                clean_prefix,
                deleted,
            )
        return deleted

    async def delete_prefix(self, prefix: str) -> int:
        """按前缀安全分页清理七牛云中的历史插图对象，返回实际删除对象数。"""
        clean_prefix = (prefix or "").strip().lstrip("/")
        if not clean_prefix:
            raise ValueError("拒绝按空前缀或根路径删除七牛云对象，以防止误删整个存储空间")
        if not self.is_configured:
            return 0
        return await asyncio.to_thread(self._delete_prefix_sync, clean_prefix)


def build_asset_store(rag_settings: RAGSettings | None = None) -> QiniuAssetStore | None:
    """根据 RAG 配置构造七牛云 OSS 图片存储客户端；未完整配置时安全降级返回 None。

    优先级：显式 `KB_ASSET_*` 非空项优先，否则回退复用项目既有 `OSS_*` 环境变量。
    当 `OSS_PROVIDER` 显式配置为非 `QINIU` 值且未提供完整 `KB_ASSET_*` 覆写时，安全降级返回 None。
    """
    cfg = rag_settings if rag_settings is not None else settings.rag

    oss_provider = (cfg.oss_provider or "").strip()
    kb_ak = (cfg.kb_asset_access_key or "").strip()
    kb_sk = (cfg.kb_asset_secret_key or "").strip()
    kb_bucket = (cfg.kb_asset_bucket or "").strip()
    kb_base_url = (cfg.kb_asset_public_base_url or "").strip()

    is_non_qiniu_provider = bool(oss_provider) and oss_provider.upper() != "QINIU"
    if is_non_qiniu_provider:
        access_key = kb_ak
        secret_key = kb_sk
        bucket = kb_bucket
        raw_base_url = kb_base_url
        default_scheme = "https"
        if not all((access_key, secret_key, bucket, raw_base_url)):
            logger.warning(
                "检测到 OSS_PROVIDER=%s（非 QINIU）且未配置完整 KB_ASSET_* 七牛云覆写，已跳过知识库插图上传",
                oss_provider,
            )
            return None
    else:
        access_key = kb_ak or (cfg.oss_access_key or "").strip()
        secret_key = kb_sk or (cfg.oss_secret_key or "").strip()
        bucket = kb_bucket or (cfg.oss_bucket_name or "").strip()
        raw_base_url = kb_base_url or (cfg.oss_domain or "").strip()
        default_scheme = (cfg.oss_scheme or "").strip() or "https"

    store = QiniuAssetStore(
        access_key=access_key,
        secret_key=secret_key,
        bucket=bucket,
        public_base_url=raw_base_url,
        default_scheme=default_scheme,
        key_prefix=cfg.kb_asset_key_prefix,
    )
    if not store.is_configured:
        if any((access_key, secret_key, bucket, raw_base_url)):
            missing = [
                name
                for name, val in (
                    ("access_key", access_key),
                    ("secret_key", secret_key),
                    ("bucket", bucket),
                    ("public_base_url", store.public_base_url),
                )
                if not val
            ]
            logger.warning(
                "七牛云 OSS 配置不完整（缺少 %s），已安全降级跳过知识库插图上传",
                ", ".join(missing),
            )
        return None
    return store
