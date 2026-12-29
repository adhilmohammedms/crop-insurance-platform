"""The web API. Started with: uvicorn app.main:app"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException

from .config import get_settings
from .errors import AppError
from .routers import farmer, officer, shared

log = logging.getLogger("api")
app = FastAPI(title="Crop insurance API", docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(shared.public)
app.include_router(farmer.router)
app.include_router(officer.router)

FIELD_MESSAGES = {
    "phone": "Please enter a 10-digit mobile number.",
    "password": "The password needs at least 8 characters.",
    "account_number": "The account number should have 9 to 18 digits.",
    "bank_code": "The IFSC code has 11 characters, for example ABCD0123456.",
    "area_hectares": "Please enter the area in hectares, between 0.01 and 100.",
    "description": "Please describe the damage in 10 to 2000 characters.",
    "damage_at": "Please enter the date and time of the damage.",
    "amount": "Please enter an amount above zero.",
    "outline": "Please mark at least 3 corners of the field.",
}


@app.middleware("http")
async def limits_and_headers(request: Request, call_next):
    limit = (get_settings().max_aerial_mb + 2) * 1024 * 1024 if "multipart/" in request.headers.get("content-type", "") else 256 * 1024
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > limit:
        return JSONResponse(AppError(413, "file_too_large", f"This file is too large. The limit is {get_settings().max_aerial_mb} MB.").body(), 413)
    response = await call_next(request)
    response.headers.setdefault("Cache-Control", "no-store")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    return response


@app.exception_handler(AppError)
async def app_error(_: Request, exc: AppError):
    return JSONResponse(exc.body(), exc.status)


@app.exception_handler(RequestValidationError)
async def bad_form(_: Request, exc: RequestValidationError):
    first = exc.errors()[0]
    field = next((str(part) for part in reversed(first.get("loc", ())) if isinstance(part, str) and part not in ("body", "query", "path")), None)
    own = str(first.get("ctx", {}).get("error", "")) if first.get("type") == "value_error" else ""
    message = own or FIELD_MESSAGES.get(field or "", "Please check this field and try again.")
    return JSONResponse(AppError(422, "check_form", message, field).body(), 422)


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException):
    message = {404: "This page was not found.", 405: "This is not possible here."}.get(exc.status_code, "The request could not be handled.")
    return JSONResponse(AppError(exc.status_code, "not_found" if exc.status_code == 404 else "bad_request", message).body(), exc.status_code)


@app.exception_handler(OperationalError)
async def database_down(_: Request, exc: OperationalError):
    log.error("database problem: %s", exc.orig)
    return JSONResponse(AppError(503, "database_down", "The server is starting or busy. Please try again in a moment.").body(), 503)


@app.exception_handler(Exception)
async def unexpected(_: Request, exc: Exception):
    log.exception("unexpected error", exc_info=exc)
    return JSONResponse(AppError(500, "server_error", "Something went wrong on our side. Please try again.").body(), 500)
