from pathlib import Path

from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict

# 定位到 sz-agent 项目根目录，用于读取 .env 配置
APP_ROOT = Path(__file__).resolve().parents[2]


class EnvSettings(BaseSettings):
    """环境变量读取基类，统一从 sz-agent/.env 加载配置。"""

    model_config = SettingsConfigDict(
        env_file=(APP_ROOT / ".env",),
        env_file_encoding="utf-8",
        extra="ignore",
    )


class AppSettings(EnvSettings):
    """应用基础配置。"""

    name: str = Field(alias="APP_NAME", default="咔嗒造物智能客服 MVP")
    host: str = Field(alias="APP_HOST", default="127.0.0.1")
    port: int = Field(alias="APP_PORT", default=8000)
    debug: bool = Field(alias="APP_DEBUG", default=True)
    internal_secret: str = Field(
        alias="AGENT_INTERNAL_SECRET",
        default="kada-local-internal-secret",
    )


class DatabaseSettings(EnvSettings):
    """PostgreSQL 业务库与检查点连接池配置。"""

    dsn: str = Field(
        alias="POSTGRES_DSN",
        default="postgresql+asyncpg://kada:kada_pass@127.0.0.1:5432/kada_cs",
    )
    echo: bool = Field(alias="DB_ECHO", default=False)
    pool_size: int = Field(alias="DB_POOL_SIZE", default=5)
    max_overflow: int = Field(alias="DB_MAX_OVERFLOW", default=10)
    pool_timeout: int = Field(alias="DB_POOL_TIMEOUT", default=30)
    pool_recycle: int = Field(alias="DB_POOL_RECYCLE", default=1800)

    @computed_field
    @property
    def url(self) -> str:
        """返回供 SQLAlchemy 异步引擎使用的数据库连接串。"""
        return self.dsn

    @computed_field
    @property
    def checkpoint_url(self) -> str:
        """将 SQLAlchemy 方言前缀转为 psycopg 原生 postgresql:// 连接串。"""
        for prefix in (
            "postgresql+asyncpg://",
            "postgresql+psycopg://",
            "postgres+asyncpg://",
        ):
            if self.dsn.startswith(prefix):
                return "postgresql://" + self.dsn[len(prefix) :]
        return self.dsn


class LLMSettings(EnvSettings):
    """大模型配置（默认适配 DeepSeek 官方接口）。"""

    api_key: str = Field(alias="DEEPSEEK_API_KEY", default="")
    base_url: str = Field(alias="DEEPSEEK_BASE_URL", default="https://api.deepseek.com")
    chat_model: str = Field(alias="DEEPSEEK_MODEL", default="deepseek-chat")


class LoggingSettings(EnvSettings):
    """日志级别配置。"""

    level: str = Field(alias="LOGGING_LEVEL", default="INFO")


class RedisSettings(EnvSettings):
    """Redis 连接与访客临时会话 TTL 配置。"""

    url: str = Field(
        alias="REDIS_URL",
        default="redis://:123456@127.0.0.1:6379/1",
    )
    guest_session_ttl_seconds: int = Field(
        alias="GUEST_SESSION_TTL_SECONDS",
        default=86400,
        ge=60,
    )
    guest_max_sessions: int = Field(
        alias="GUEST_MAX_SESSIONS",
        default=20,
        ge=1,
        le=100,
    )
    guest_max_messages: int = Field(
        alias="GUEST_MAX_MESSAGES",
        default=60,
        ge=4,
        le=200,
    )
    key_prefix: str = Field(
        alias="REDIS_GUEST_KEY_PREFIX",
        default="kada:cs:guest",
    )


class MallSettings(EnvSettings):
    """Java 商城内网接口配置。"""

    base_url: str = Field(
        alias="JAVA_INTERNAL_BASE_URL",
        default="http://127.0.0.1:9991/api",
    )
    timeout_seconds: float = Field(alias="JAVA_INTERNAL_TIMEOUT_SECONDS", default=15.0)


class RAGSettings(EnvSettings):
    """RAG 知识库构建与混合检索配置。"""

    milvus_uri: str = Field(alias="MILVUS_URI", default="http://127.0.0.1:19530")
    milvus_token: str = Field(alias="MILVUS_TOKEN", default="")
    milvus_collection: str = Field(alias="MILVUS_COLLECTION", default="kada_cs_kb_chunks")
    dashscope_api_key: str = Field(alias="DASHSCOPE_API_KEY", default="")
    dashscope_base_url: str = Field(
        alias="DASHSCOPE_BASE_URL",
        default="https://dashscope.aliyuncs.com/compatible-mode/v1",
    )
    embedding_model: str = Field(alias="QWEN_EMBEDDING_MODEL", default="text-embedding-v4")
    embedding_dimensions: int = Field(alias="QWEN_EMBEDDING_DIMENSIONS", default=1024)
    rerank_model: str = Field(alias="RAG_RERANK_MODEL", default="gte-rerank-v2")
    rerank_url: str = Field(
        alias="RAG_RERANK_URL",
        default="https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank",
    )
    rerank_min_score: float = Field(alias="RAG_RERANK_MIN_SCORE", default=0.15)
    mineru_mode: str = Field(alias="MINERU_MODE", default="cloud_api")
    mineru_api_token: str = Field(alias="MINERU_API_TOKEN", default="")
    mineru_base_url: str = Field(alias="MINERU_BASE_URL", default="")
    kb_storage_dir: str = Field(alias="KB_STORAGE_DIR", default="./storage/kb_docs")
    knowledge_docs_dir: str = Field(alias="KNOWLEDGE_DOCS_DIR", default="./knowledge_docs")
    chunk_size: int = Field(alias="RAG_CHILD_CHUNK_SIZE", default=500)
    chunk_overlap: int = Field(alias="RAG_CHILD_CHUNK_OVERLAP", default=50)
    enable_query_rewrite: bool = Field(alias="RAG_ENABLE_QUERY_REWRITE", default=True)
    enable_hyde: bool = Field(alias="RAG_ENABLE_HYDE", default=True)
    enable_multi_hop: bool = Field(alias="RAG_ENABLE_MULTI_HOP", default=True)
    fetch_k: int = Field(alias="RAG_FETCH_K", default=12)
    default_top_k: int = Field(alias="RAG_DEFAULT_TOP_K", default=4)
    vl_model: str = Field(alias="QWEN_VL_MODEL", default="qwen3-vl-plus")
    vl_timeout_seconds: int = Field(alias="QWEN_VL_TIMEOUT_SECONDS", default=120)
    vl_high_resolution: bool = Field(alias="QWEN_VL_HIGH_RES", default=True)
    manual_render_dpi: int = Field(alias="MANUAL_RENDER_DPI", default=300)
    # 知识库插图七牛云 OSS 配置（优先读取 KB_ASSET_* 显式覆写，否则直接复用项目既有 OSS_* 配置）
    oss_provider: str = Field(alias="OSS_PROVIDER", default="")
    oss_endpoint: str = Field(alias="OSS_ENDPOINT", default="")
    oss_access_key: str = Field(alias="OSS_ACCESS_KEY", default="")
    oss_secret_key: str = Field(alias="OSS_SECRET_KEY", default="")
    oss_bucket_name: str = Field(alias="OSS_BUCKET_NAME", default="")
    oss_domain: str = Field(alias="OSS_DOMAIN", default="")
    oss_scheme: str = Field(alias="OSS_SCHEME", default="")
    kb_asset_access_key: str = Field(alias="KB_ASSET_ACCESS_KEY", default="")
    kb_asset_secret_key: str = Field(alias="KB_ASSET_SECRET_KEY", default="")
    kb_asset_bucket: str = Field(alias="KB_ASSET_BUCKET", default="")
    kb_asset_public_base_url: str = Field(alias="KB_ASSET_PUBLIC_BASE_URL", default="")
    kb_asset_key_prefix: str = Field(alias="KB_ASSET_KEY_PREFIX", default="kb-assets")


class Settings(BaseSettings):
    """全局聚合配置对象。"""

    app: AppSettings = Field(default_factory=AppSettings)
    db: DatabaseSettings = Field(default_factory=DatabaseSettings)
    llm: LLMSettings = Field(default_factory=LLMSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)
    redis: RedisSettings = Field(default_factory=RedisSettings)
    mall: MallSettings = Field(default_factory=MallSettings)
    rag: RAGSettings = Field(default_factory=RAGSettings)


# 模块导入即完成初始化，供全局直接引用
settings = Settings()
