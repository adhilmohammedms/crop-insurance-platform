"""Phone notifications (Web Push). Works with the app closed, once the farmer has allowed it."""

from __future__ import annotations

import base64
import json
from functools import lru_cache
from urllib.parse import urlsplit

import requests
from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid
from pywebpush import WebPushException, webpush
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Claim, Notification, PushSubscription


@lru_cache
def vapid() -> Vapid:
    return Vapid.from_pem(get_settings().secret("vapid_private.pem").encode())


def allowed(endpoint: str) -> bool:
    """Only the well-known services of the browsers. The server must not be sent to any other address."""
    try:
        parts = urlsplit(endpoint)
        host, port = (parts.hostname or "").lower(), parts.port
    except ValueError:
        return False
    return parts.scheme == "https" and port in (None, 443) and not parts.username and any(
        host == known or host.endswith("." + known) for known in get_settings().push_hosts)


class DirectOnly(requests.Session):
    """Never follows a redirect to somewhere else."""

    def request(self, *args, **kwargs):
        return super().request(*args, **{**kwargs, "allow_redirects": False})


def public_key() -> str:
    """The API only has this half. The private half, which signs the notifications, is with the worker."""
    ready = get_settings().secrets_dir / "vapid_public.txt"
    if ready.exists():
        return ready.read_text(encoding="utf-8").strip()
    raw = vapid().public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def deliver(db: Session, note: Notification) -> None:
    """Send one notification to every phone of that person. Dead subscriptions are removed."""
    claim = db.get(Claim, note.claim_id) if note.claim_id else None
    payload = json.dumps({"title": note.title, "body": note.body, "tag": str(note.id),
                          "url": f"/claims/{claim.code}" if claim else "/"})
    failed = False
    for target in db.scalars(select(PushSubscription).where(PushSubscription.user_id == note.user_id)):
        if not allowed(target.endpoint):
            db.delete(target)
            continue
        try:
            webpush({"endpoint": target.endpoint, "keys": target.keys}, payload, vapid_private_key=vapid(),
                    vapid_claims={"sub": get_settings().push_contact}, ttl=86_400, timeout=(5, 5), requests_session=DirectOnly())
        except WebPushException as exc:
            status = getattr(exc.response, "status_code", None)
            if status in (404, 410):
                db.delete(target)
            else:
                failed = True
        except Exception:  # noqa: BLE001 - a network problem must not stop the worker
            failed = True
    note.push_attempts += 1
    if not failed:
        note.push_state = "sent"
    elif note.push_attempts >= 5:
        note.push_state = "failed"
