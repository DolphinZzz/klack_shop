from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit

from fastapi import Request
from redis.asyncio import Redis

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_redis_client: Redis | None = None


def _mask_redis_url(url: str) -> str:
    """脱敏 Redis 连接串中的密码，避免日志泄露敏感凭据。"""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "<invalid-redis-url>"
    if parts.password is None:
        return url
    host_port = parts.hostname or ""
    if parts.port is not None:
        host_port = f"{host_port}:{parts.port}"
    userinfo = f"{parts.username or ''}:***@" if parts.username else ":***@"
    return urlunsplit((parts.scheme, f"{userinfo}{host_port}", parts.path, parts.query, parts.fragment))


async def init_redis() -> Redis:
    """初始化全局异步 Redis 客户端并探测连通性（不可达仅告警，不阻塞已登录服务）。"""
    global _redis_client
    if _redis_client is not None:
        return _redis_client

    client = Redis.from_url(settings.redis.url, decode_responses=True)
    masked_url = _mask_redis_url(settings.redis.url)
    try:
        await client.ping()
        logger.info("Redis 访客会话客户端初始化成功: %s", masked_url)
    except Exception as exc:
        logger.warning("Redis 启动连通性探测失败（不影响已登录用户的数据库会话）: url=%s err=%s", masked_url, exc)
    _redis_client = client
    return client


def get_redis() -> Redis:
    """获取或懒创建全局异步 Redis 客户端。"""
    global _redis_client
    if _redis_client is None:
        _redis_client = Redis.from_url(settings.redis.url, decode_responses=True)
    return _redis_client


def get_redis_from_request(request: Request) -> Redis:
    """优先从 FastAPI app.state 读取 Redis 客户端，便于测试注入 FakeAsyncRedis。"""
    app_redis = getattr(request.app.state, "redis", None)
    if app_redis is not None:
        return app_redis
    return get_redis()


async def close_redis() -> None:
    """停机时释放异步 Redis 客户端连接池。"""
    global _redis_client
    client = _redis_client
    _redis_client = None
    if client is not None:
        await client.aclose()
        logger.info("Redis 客户端已关闭")
