from __future__ import annotations

import logging
import sys


def _log_level(level: str) -> int:
    """将字符串日志级别转换为标准库 logging 常量。"""
    return getattr(logging, level.strip().upper(), logging.INFO)


def configure_logging(level: str = "INFO") -> None:
    """配置控制台标准输出日志并抑制第三方库冗余日志。"""
    log_level = _log_level(level)

    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)
    root_logger.handlers.clear()

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(log_level)
    console_handler.setFormatter(
        logging.Formatter(
            fmt="[%(asctime)s] [%(levelname)s] [%(name)s] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    root_logger.addHandler(console_handler)

    # 非 DEBUG 模式下收紧数据库与 HTTP 客户端日志级别
    logging.getLogger("sqlalchemy.engine").setLevel(
        logging.INFO if log_level == logging.DEBUG else logging.WARNING
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """获取标准库 Logger 实例。"""
    return logging.getLogger(name)
