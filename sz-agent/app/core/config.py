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


class Settings(BaseSettings):
    """全局聚合配置对象。"""

    app: AppSettings = Field(default_factory=AppSettings)
    db: DatabaseSettings = Field(default_factory=DatabaseSettings)
    llm: LLMSettings = Field(default_factory=LLMSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)


# 模块导入即完成初始化，供全局直接引用
settings = Settings()
