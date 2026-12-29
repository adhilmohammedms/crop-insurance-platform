"""Passwords, sign-in sessions, repeated-login limits and role checks."""

from __future__ import annotations

import datetime as dt
import hashlib
import secrets
import uuid
from typing import Optional

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, Request, Response
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .errors import AppError
from .models import Farmer, LoginAttempt, LoginSession, User

_hasher = PasswordHasher(time_cost=2, memory_cost=19 * 1024, parallelism=1)
_dummy_hash = _hasher.hash(secrets.token_hex(16))
COOKIES = {"farmer": "farmer_session", "officer": "officer_session"}


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def check_password(stored: Optional[str], password: str) -> bool:
    """Takes the same time for unknown accounts, so it does not reveal which ones exist."""
    try:
        return _hasher.verify(stored or _dummy_hash, password) and stored is not None
    except (VerificationError, InvalidHashError):
        return False


def client_address(request: Request) -> str:
    """The gateway sets X-Real-IP itself and drops whatever the visitor sent."""
    return (request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown"))[:64]


# ---------------------------------------------------------------- login limits

def _failures(db: Session, kind: str, since: dt.datetime, **where) -> int:
    query = select(func.count()).select_from(LoginAttempt).where(
        LoginAttempt.kind == kind, LoginAttempt.ok.is_(False), LoginAttempt.at > since
    )
    for column, value in where.items():
        query = query.where(getattr(LoginAttempt, column) == value)
    return db.scalar(query) or 0


def too_many(minutes: int) -> AppError:
    return AppError(429, "too_many_attempts", f"Too many attempts. Please wait {minutes} minutes and try again.")


def guard_login(db: Session, kind: str, login: str, address: str) -> None:
    s = get_settings()
    since = now() - dt.timedelta(minutes=s.login_window_minutes)
    # Somebody else's wrong passwords must not lock a person out, so the limit for the whole account does
    # not count for an address from which this person has logged in before.
    known = db.scalar(select(LoginAttempt.id).where(LoginAttempt.kind == kind, LoginAttempt.login == login,
                                                    LoginAttempt.address == address, LoginAttempt.ok).limit(1))
    if (
        _failures(db, kind, since, login=login, address=address) >= s.login_max_failures
        or (not known and _failures(db, kind, since, login=login) >= s.login_max_failures_account)
        or _failures(db, kind, since, address=address) >= s.login_max_failures_address
    ):
        raise too_many(s.login_window_minutes)


def guard_register(db: Session, address: str) -> None:
    since = now() - dt.timedelta(hours=1)
    count = db.scalar(select(func.count()).select_from(LoginAttempt).where(
        LoginAttempt.kind == "register", LoginAttempt.address == address, LoginAttempt.at > since)) or 0
    if count >= get_settings().register_max_per_hour:
        raise too_many(60)


def note_attempt(db: Session, kind: str, login: str, address: str, ok: bool) -> None:
    db.add(LoginAttempt(kind=kind, login=login[:80], address=address, ok=ok))
    if ok and kind != "register":      # a correct login clears that person's earlier typing mistakes
        db.execute(delete(LoginAttempt).where(
            LoginAttempt.kind == kind, LoginAttempt.login == login, LoginAttempt.address == address,
            LoginAttempt.ok.is_(False)))


def login(db: Session, role: str, name: str, password: str, request: Request, response: Response) -> User:
    address = client_address(request)
    guard_login(db, role, name, address)
    user = db.scalar(select(User).where(User.role == role, User.login == name))
    good = check_password(user.password_hash if user else None, password)
    if not (good and user and user.active):
        note_attempt(db, role, name, address, False)
        db.commit()
        what = "phone number" if role == "farmer" else "officer ID"
        raise AppError(401, "wrong_login", f"The {what} or password is not correct.")
    note_attempt(db, role, name, address, True)
    start_session(db, user, request, response)
    return user


# ---------------------------------------------------------------- sessions

def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(db: Session, user: User, request: Request, response: Response) -> None:
    s = get_settings()
    lifetime = dt.timedelta(days=s.farmer_session_days) if user.role == "farmer" else dt.timedelta(hours=s.officer_session_hours)
    token = secrets.token_urlsafe(32)
    db.execute(delete(LoginSession).where(LoginSession.expires_at < now()))
    db.add(LoginSession(token_hash=_digest(token), user_id=user.id, role=user.role, expires_at=now() + lifetime))
    response.set_cookie(
        COOKIES[user.role], token, max_age=int(lifetime.total_seconds()), httponly=True, samesite="lax",
        secure=request.headers.get("x-forwarded-proto") == "https", path="/api/" + user.role,
    )


def end_session(db: Session, role: str, request: Request, response: Response) -> None:
    token = request.cookies.get(COOKIES[role])
    if token:
        db.execute(delete(LoginSession).where(LoginSession.token_hash == _digest(token)))
    response.delete_cookie(COOKIES[role], path="/api/" + role)


def is_logged_in(db: Session, role: str, token: Optional[str]) -> bool:
    return bool(token) and db.scalar(select(LoginSession.user_id).join(User, User.id == LoginSession.user_id).where(
        LoginSession.token_hash == _digest(token), LoginSession.expires_at > now(), LoginSession.role == role, User.active.is_(True))) is not None


def _user_for(db: Session, role: str, request: Request) -> User:
    token = request.cookies.get(COOKIES[role])
    if token:
        row = db.execute(
            select(User).join(LoginSession, LoginSession.user_id == User.id).where(
                LoginSession.token_hash == _digest(token), LoginSession.expires_at > now(),
                LoginSession.role == role, User.role == role, User.active.is_(True))
        ).scalar_one_or_none()
        if row:
            return row
    raise AppError(401, "login_needed", "Please log in to continue.")


def current_officer(request: Request, db: Session = Depends(get_db)) -> User:
    return _user_for(db, "officer", request)


def current_farmer(request: Request, db: Session = Depends(get_db)) -> Farmer:
    user = _user_for(db, "farmer", request)
    assert user.farmer is not None
    # The app says for whom it is working. On a shared phone somebody else may have logged in since.
    meant = request.headers.get("x-crop-farmer")
    if meant and meant != str(user.id):
        raise AppError(401, "other_account", "Somebody else is logged in on this phone now. Please log in again.")
    return user.farmer


def require_app_header(request: Request) -> None:
    """
    Cross-site request protection. Other websites cannot add this header without our permission, so a
    request that changes something must carry it. Cookies are also SameSite=Lax.
    """
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("x-crop-app") != "1":
        raise AppError(403, "bad_request", "This request did not come from the app.")


def make_salt() -> str:
    return secrets.token_hex(16)


def new_id() -> uuid.UUID:
    return uuid.uuid4()
