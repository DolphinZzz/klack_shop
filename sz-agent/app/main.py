from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.agents.orchestrator import init_customer_agent
from app.core.config import settings
from app.core.exceptions import ApplicationError
from app.core.logging import configure_logging, get_logger
from app.modules.chat.router import router as chat_router
from app.modules.chat_thread.router import router as chat_thread_router
from app.modules.client_compat.router import router as client_compat_router
from app.modules.kb_admin.router import router as kb_admin_router
from app.modules.tickets.router import admin_router as admin_tickets_router

# 初始化全局控制台日志
configure_logging(settings.logging.level)
logger = get_logger(__name__)

# Checkpointer和底层连接池的生命周期也都交给FastAPI管理
@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理：启动时初始化数据库连接、Checkpointer 与编译后的状态图。"""
    logger.info("【%s】应用启动中...", settings.app.name)
    from app.infra.checkpointer import close_checkpointer, init_checkpointer
    from app.infra.database import close_database, init_database
    from app.infra.redis_client import close_redis, init_redis

    try:
        # 1. 初始化数据库连接池并自动建表
        await init_database()
        # 2. 初始化访客 Redis 会话客户端
        app.state.redis = await init_redis()
        # 3. 初始化 LangGraph PostgreSQL 检查点保存器
        checkpointer = await init_checkpointer()
        # 4. 编译已登录用户主状态图与未登录访客无状态图并挂载到全局 app.state
        app.state.agent = await init_customer_agent(checkpointer)
        app.state.guest_agent = await init_customer_agent(None, guest_mode=True)
        yield
    finally:
        logger.info("应用关闭中...")
        from app.infra.mall_client import close_mall_client
        from app.rag import close_rag

        close_rag()
        await close_mall_client()
        await close_redis()
        await close_database()
        await close_checkpointer()


app = FastAPI(
    title=settings.app.name,
    debug=settings.app.debug,
    lifespan=lifespan,
)

# 跨站与前端跨域由 Java 网关（:9991）统一处理，Python 内网服务不再重复添加 Access-Control-* 响应头


@app.get("/health", summary="健康检测接口")
async def health_check() -> dict[str, str]:
    """基础健康探活接口。"""
    return {"status": "ok"}


@app.exception_handler(ApplicationError)
def handle_application_error(request: Request, exc: ApplicationError) -> JSONResponse:
    """统一将自定义业务异常转换为标准 JSON 响应。"""
    logger.warning("业务异常: path=%s code=%s message=%s", request.url.path, exc.code, exc.message)
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "code": exc.code,
            "message": exc.message,
        },
    )


app.include_router(chat_router)
app.include_router(chat_thread_router)
app.include_router(client_compat_router)
app.include_router(kb_admin_router)
app.include_router(admin_tickets_router)


if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=settings.app.host,
        port=settings.app.port,
        reload=False,
    )
