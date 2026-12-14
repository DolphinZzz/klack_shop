from collections.abc import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.common.models import Base
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

if not settings.db or not settings.db.url:
    raise RuntimeError("POSTGRES_DSN 未配置，初始化数据库失败")

# 创建异步数据库引擎
engine: AsyncEngine = create_async_engine(
    settings.db.url,
    echo=settings.db.echo,
    pool_size=settings.db.pool_size,
    max_overflow=settings.db.max_overflow,
    pool_timeout=settings.db.pool_timeout,
    pool_recycle=settings.db.pool_recycle,
    pool_pre_ping=True,
)

# 创建异步 Session 工厂
AsyncSessionFactory = async_sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False,
)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """为每个 FastAPI 请求提供独立的异步数据库会话。"""
    async with AsyncSessionFactory() as session:
        yield session


async def init_database() -> None:
    """校验数据库连通性并幂等创建 MVP 所需的业务表。"""
    import app.modules.chat_thread.models  # noqa: F401 - 确保 ORM 表注册到 Base.metadata
    import app.modules.tickets.models  # noqa: F401 - 确保工单表与回复流水表注册到 Base.metadata
    import app.rag.models  # noqa: F401 - 确保 RAG 文档与父子分块表注册到 Base.metadata

    async with engine.begin() as conn:
        await conn.execute(text("SELECT 1"))
        await conn.run_sync(Base.metadata.create_all)
        if conn.dialect.name == "postgresql":
            await conn.execute(
                text(
                    "ALTER TABLE cs_tickets DROP CONSTRAINT IF EXISTS cs_tickets_session_id_fkey"
                )
            )
            await conn.execute(
                text(
                    "ALTER TABLE kb_documents ADD COLUMN IF NOT EXISTS panels_per_page INTEGER NOT NULL DEFAULT 1"
                )
            )
    logger.info("数据库连接池与业务表初始化成功")


async def close_database() -> None:
    """关闭数据库引擎并释放连接池资源。"""
    await engine.dispose()
    logger.info("数据库连接池已关闭")
