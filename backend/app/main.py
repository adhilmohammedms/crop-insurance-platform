"""The web API. Started with: uvicorn app.main:app"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError, OperationalError
from starlette.exceptions import HTTPException

from .errors import AppError
from .limits import RequestLimits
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
    "ground_cm": "Please enter how many centimetres one pixel shows, between 0.1 and 1000.",
    "seen": "Please open the claim again before you decide.",
}


app.add_middleware(RequestLimits)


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
    code, message = {404: ("not_found", "This page was not found."), 405: ("bad_request", "This is not possible here."),
                     413: ("file_too_large", "This file is too large.")}.get(exc.status_code, ("bad_request", "The request could not be handled."))
    return JSONResponse(AppError(exc.status_code, code, message).body(), exc.status_code)


@app.exception_handler(DataError)
async def strange_text(_: Request, exc: DataError):
    """For example an invisible character in an address, which the database cannot store or look for."""
    log.warning("refused by the database: %s", exc.orig)
    return JSONResponse(AppError(422, "check_form", "Please remove special characters and try again.").body(), 422)


@app.exception_handler(OperationalError)
async def database_down(_: Request, exc: OperationalError):
    log.error("database problem: %s", exc.orig)
    return JSONResponse(AppError(503, "database_down", "The server is starting or busy. Please try again in a moment.").body(), 503)


@app.exception_handler(Exception)
async def unexpected(_: Request, exc: Exception):
    log.exception("unexpected error", exc_info=exc)
    return JSONResponse(AppError(500, "server_error", "Something went wrong on our side. Please try again.").body(), 500)
