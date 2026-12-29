"""
Limits on what a request may send, checked before anything of it is stored.

FastAPI reads a whole form before it looks at the login. So this sits in front of it: a large upload is
only accepted on the two upload addresses and only from somebody who is logged in, and the bytes are
counted while they arrive, because a visitor can leave out or fake the announced size.
"""

from __future__ import annotations

import re
from http.cookies import CookieError, SimpleCookie

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse

from .config import get_settings
from .db import session_scope
from .errors import AppError
from .security import COOKIES, is_logged_in

UPLOADS = re.compile(r"^/api/(farmer/files|officer/claims/[^/]+/aerial)$")
FORM_BYTES = 256 * 1024


def too_large(uploading: bool) -> AppError:
    return AppError(413, "file_too_large", f"This file is too large. The limit is {get_settings().max_aerial_mb} MB." if uploading else "This is too much text.")


def _logged_in(role: str, cookie_header: str) -> bool:
    try:
        cookie = SimpleCookie(cookie_header).get(COOKIES[role])
    except CookieError:
        return False
    with session_scope() as db:
        return is_logged_in(db, role, cookie.value if cookie else None)


class RequestLimits:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        uploading = scope["method"] == "POST" and UPLOADS.match(scope["path"])
        limit = (get_settings().max_aerial_mb + 2) * 1024 * 1024 if uploading else FORM_BYTES
        headers = {name.lower(): value.decode("latin-1") for name, value in scope["headers"]}

        async def refuse(error: AppError):
            await JSONResponse(error.body(), error.status, {"Connection": "close"})(scope, receive, send)

        announced = headers.get(b"content-length", "")
        if announced.isdigit() and int(announced) > limit:
            return await refuse(too_large(bool(uploading)))
        if uploading:
            role = "farmer" if uploading[1].startswith("farmer") else "officer"
            if not await run_in_threadpool(_logged_in, role, headers.get(b"cookie", "")):
                return await refuse(AppError(401, "login_needed", "Please log in to continue."))
        arrived = 0

        async def counted():
            nonlocal arrived
            message = await receive()
            arrived += len(message.get("body", b""))
            if arrived > limit:
                raise HTTPException(413)
            return message

        async def with_headers(message):
            if message["type"] == "http.response.start":
                answer = MutableHeaders(scope=message)
                answer.setdefault("Cache-Control", "no-store")
                answer.setdefault("X-Content-Type-Options", "nosniff")
            await send(message)

        await self.app(scope, counted, with_headers)
