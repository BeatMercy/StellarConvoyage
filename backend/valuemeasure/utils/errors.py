"""统一异常体系：API 层直接映射为 JSON 错误响应。"""

from __future__ import annotations


class AppError(Exception):
    """业务异常基类。"""

    code = "error"
    status = 500

    def __init__(self, message: str, *, details: object | None = None, code: str | None = None):
        super().__init__(message)
        self.message = message
        self.details = details
        if code:
            self.code = code

    def to_dict(self) -> dict:
        payload = {"code": self.code, "message": self.message}
        if self.details is not None:
            payload["details"] = self.details
        return payload


class ValidationError(AppError):
    code = "validation_error"
    status = 400


class NotFoundError(AppError):
    code = "not_found"
    status = 404


class ConflictError(AppError):
    code = "conflict"
    status = 409


class DataSourceError(AppError):
    code = "data_source_error"
    status = 502


class InternalError(AppError):
    code = "internal_error"
    status = 500
