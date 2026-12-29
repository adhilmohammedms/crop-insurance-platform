"""Errors that are safe and useful to show to the person using the app."""

from __future__ import annotations

from typing import Optional


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str, field: Optional[str] = None, **extra):
        super().__init__(message)
        self.status, self.code, self.message, self.field, self.extra = status, code, message, field, extra

    def body(self) -> dict:
        body = {"code": self.code, "message": self.message, **self.extra}
        if self.field:
            body["field"] = self.field
        return {"error": body}


def not_found(what: str = "This page") -> AppError:
    return AppError(404, "not_found", f"{what} was not found.")
