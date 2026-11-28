from app.core.exceptions import ApplicationError


class ChatThreadNotFound(ApplicationError):
    """当前会话不存在或不属于当前用户异常。"""

    status_code: int = 404
    code: str = "CHAT_THREAD_NOT_FOUND"
    message: str = "当前会话不存在或不属于当前用户"
