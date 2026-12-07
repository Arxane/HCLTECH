"""Business errors raised by services; main.py turns them into HTTP responses."""


class BusinessError(Exception):
    status_code = 400

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.message = message
        if status_code:
            self.status_code = status_code


class NotFound(BusinessError):
    status_code = 404


class Forbidden(BusinessError):
    status_code = 403


class Conflict(BusinessError):
    status_code = 409
