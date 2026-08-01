class AppError(Exception):
    """业务异常基类，status_code 映射为 HTTP 状态码。"""

    status_code = 400

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


class NotFoundError(AppError):
    status_code = 404


class ConflictError(AppError):
    status_code = 409


class InvalidStateError(AppError):
    status_code = 422
