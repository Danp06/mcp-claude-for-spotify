class AppError(Exception):
    """Error con un mensaje pensado para mostrarse al usuario."""


class LoginRequired(AppError):
    pass


class ApiError(AppError):
    def __init__(self, status: int, message: str, reason: str | None = None):
        super().__init__(message)
        self.status = status
        self.reason = reason
