"""Pieces used by both portals, plus the public lists."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Response, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .. import catalog, views
from ..config import get_settings
from ..db import get_db
from ..errors import AppError, not_found
from ..models import ClaimFile, Notification, Product, Scan, User
from ..security import now
from ..services import files as store

public = APIRouter(prefix="/api/public")


@public.get("/health")
def health(db: Session = Depends(get_db)) -> dict:
    db.execute(text("select 1"))
    return {"ok": True}


@public.get("/options")
def options(db: Session = Depends(get_db)) -> dict:
    s = get_settings()
    return {
        "crops": catalog.CROPS, "causes": catalog.CAUSES, "reasons": catalog.REASONS, "states": catalog.STATES,
        "products": [views.product(p) for p in db.scalars(select(Product).order_by(Product.position))],
        "limits": {"photo_mb": s.max_photo_mb, "aerial_mb": s.max_aerial_mb, "photos": s.max_photos, "claim_window_days": s.claim_window_days},
        "demo": s.demo_data,
    }


PRIVATE = {"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff",
           "Content-Security-Policy": "default-src 'none'; img-src 'self'; sandbox"}


def send_file(file: Optional[ClaimFile], variant: str) -> FileResponse:
    if file is None or variant not in ("original", "preview", "thumb"):
        raise not_found("This picture")
    path = store.shown_path(file, variant)
    if not path.is_file():
        raise not_found("This picture")
    headers = dict(PRIVATE)
    if variant == "original":
        headers["Content-Disposition"] = f'attachment; filename="{file.kind}-{str(file.id)[:8]}{path.suffix}"'
    return FileResponse(path, media_type=file.media_type if variant == "original" else "image/jpeg", headers=headers)


def send_scan_image(scan: Optional[Scan], which: str) -> FileResponse:
    if scan is None or scan.state != "done" or which not in ("photo", "flood"):
        raise not_found("This picture")
    path = store.absolute(f"{store.scan_dir(scan.source_id or scan.id)}/{which}.jpg")
    if not path.is_file():
        raise not_found("This picture")
    return FileResponse(path, media_type="image/jpeg", headers=PRIVATE)


def save_upload(db: Session, upload: UploadFile, kind: str, image_type: Optional[str], user_id: uuid.UUID,
                client_key: Optional[uuid.UUID]) -> ClaimFile:
    if kind not in ("photo", "aerial"):
        raise AppError(422, "wrong_kind", "Unknown kind of picture.")
    if kind == "aerial" and image_type not in ("infrared", "colour"):
        raise AppError(422, "image_type_needed", "Please choose whether the aerial image is infrared or colour.", "image_type")
    if client_key:
        known = db.scalar(select(ClaimFile).where(ClaimFile.client_key == client_key))
        if known:
            if known.uploaded_by != user_id:
                raise not_found("This picture")
            return known
    file = store.store_upload(upload.file, kind, image_type if kind == "aerial" else None, user_id, client_key)
    db.add(file)
    return file


def notification_list(db: Session, user: User) -> dict:
    from ..models import Claim
    rows = db.execute(select(Notification, Claim.code).outerjoin(Claim, Claim.id == Notification.claim_id)
                      .where(Notification.user_id == user.id).order_by(Notification.created_at.desc()).limit(50)).all()
    return {
        "unread": sum(n.read_at is None for n, _ in rows),
        "items": [{"id": str(n.id), "kind": n.kind, "title": n.title, "body": n.body, "claim": code,
                   "at": views.stamp(n.created_at), "read": n.read_at is not None} for n, code in rows],
    }


def mark_read(db: Session, user: User) -> Response:
    for note in db.scalars(select(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))):
        note.read_at = now()
    db.commit()
    return Response(status_code=204)


def as_utc(moment: dt.datetime) -> dt.datetime:
    from ..config import IST
    try:
        return (moment if moment.tzinfo else moment.replace(tzinfo=IST)).astimezone(dt.timezone.utc).replace(microsecond=0)
    except (OverflowError, ValueError) as exc:              # the year 1 or 9999
        raise AppError(422, "check_form", "Please check the date.", "damage_at") from exc
