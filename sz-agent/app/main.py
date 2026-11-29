from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agents.orchestrator import init_customer_agent
from app.core.config import settings
from app.core.exceptions import ApplicationError
from app.core.logging import configure_logging, get_logger
from app.modules.chat.router import router as chat_router
from app.modules.chat_thread.router import router as chat_thread_router
from app.modules.client_compat.router import router as client_compat_router

# 初始化全局控制台日志
configure_logging(settings.logging.level)
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理：启动时初始化数据库连接、Checkpointer 与编译后的状态图。"""
    logger.info("【%s】应用启动中...", settings.app.name)
    from app.infra.checkpointer import close_checkpointer, init_checkpointer
    from app.infra.database import close_database, init_database

    try:
        # 1. 初始化数据库连接池并自动建表
        await init_database()
        # 2. 初始化 LangGraph PostgreSQL 检查点保存器
        checkpointer = await init_checkpointer()
        # 3. 编译主状态图并挂载到全局 app.state
        app.state.agent = await init_customer_agent(checkpointer)
        yield
    finally:
        logger.info("应用关闭中...")
        await close_database()
        await close_checkpointer()


app = FastAPI(
    title=settings.app.name,
    debug=settings.app.debug,
    lifespan=lifespan,
)

# 开发期 CORS 跨域放行，便于前端或接口调试工具直连
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:9850",
        "http://127.0.0.1:9850",
        "http://localhost:9848",
        "http://127.0.0.1:9848",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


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


if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=settings.app.host,
        port=settings.app.port,
        reload=False,
    )
