from app.core.exceptions import ApplicationError


class TicketNotFound(ApplicationError):
    """工单不存在或无权访问。"""

    status_code = 404
    code = "TICKET_NOT_FOUND"
    message = "工单不存在"


class TicketClosed(ApplicationError):
    """已关闭的工单禁止继续回复或追问。"""

    status_code = 409
    code = "TICKET_CLOSED"
    message = "该工单已关闭，无法继续回复"
