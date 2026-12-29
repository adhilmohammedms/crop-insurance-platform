"""Officer portal. There is no registration: accounts are created with a script (app.cli)."""

from __future__ import annotations

import uuid
from typing import Literal, Optional

import httpx
from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import schemas, security, views
from ..config import get_settings
from ..db import get_db
from ..errors import AppError, not_found
from ..models import ChainJob, Claim, ClaimFile, Decision, Farmer, Policy, Product, Scan, User
from ..security import current_officer
from ..services import claims as rules
from ..services import files as store
from ..services.chain import ChainDown, ChainMismatch, get_chain
from ..services.verify import verify_claim
from .farmer import mismatch, run_verify
from .shared import mark_read, notification_list, save_upload, send_file, send_scan_image

router = APIRouter(prefix="/api/officer", dependencies=[Depends(security.require_app_header)])
OPEN = ("pending", "processing")


@router.post("/login")
def login(form: schemas.OfficerLogin, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    user = security.login(db, "officer", form.officer_id.upper(), form.password, request, response)
    db.commit()
    return {"officer": {"id": user.login, "name": user.name}}


@router.post("/logout", status_code=204)
def logout(request: Request, db: Session = Depends(get_db)) -> Response:
    response = Response(status_code=204)
    security.end_session(db, "officer", request, response)
    db.commit()
    return response


@router.get("/me")
def me(officer: User = Depends(current_officer)) -> dict:
    return {"officer": {"id": officer.login, "name": officer.name}}


# ---------------------------------------------------------------- overview and policies

@router.get("/overview")
def overview(officer: User = Depends(current_officer), db: Session = Depends(get_db)) -> dict:
    taken = {code: (count, farmers, insured) for code, count, farmers, insured in db.execute(
        select(Policy.product_code, func.count(), func.count(func.distinct(Policy.farmer_id)), func.sum(Policy.sum_insured)).group_by(Policy.product_code))}
    open_claims = dict(db.execute(select(Policy.product_code, func.count()).join(Claim, Claim.policy_id == Policy.id)
                                  .where(Claim.status.in_(OPEN)).group_by(Policy.product_code)).all())
    counts = dict(db.execute(select(Claim.status, func.count()).group_by(Claim.status)).all())
    paid = db.scalar(select(func.coalesce(func.sum(Decision.amount), 0)).join(Claim).where(Claim.status == "approved"))
    return {
        "products": [
            {**views.product(p), "policies": taken.get(p.code, (0, 0, 0))[0], "farmers": taken.get(p.code, (0, 0, 0))[1],
             "insured": int(taken.get(p.code, (0, 0, 0))[2] or 0), "open_claims": open_claims.get(p.code, 0)}
            for p in db.scalars(select(Product).order_by(Product.position))],
        "claims": {"pending": counts.get("pending", 0) + counts.get("processing", 0), "approved": counts.get("approved", 0), "rejected": counts.get("rejected", 0)},
        "paid": int(paid or 0),
    }


@router.get("/system")
def system(officer: User = Depends(current_officer), db: Session = Depends(get_db)) -> dict:
    """Is everything running? Shown as small status lights, loaded separately so it never slows a page."""
    waiting = db.scalar(select(func.count()).select_from(ChainJob).where(ChainJob.state == "waiting")) or 0
    chain, balance = "down", None
    client, problem = get_chain(), None
    try:
        client.head()
        chain = "ready" if client.attach(db) else "starting"
        if chain == "ready":
            balance = client.insurer_balance()
    except ChainMismatch as exc:
        chain, problem = "mismatch", str(exc)
    except ChainDown:
        chain = "down"
    model = {"state": "down", "infrared": False, "colour": False}
    try:
        health = httpx.get(get_settings().model_url + "/health", timeout=3).json()
        model = {"state": "ready", **health["models"]}
    except (httpx.HTTPError, ValueError, KeyError):
        pass
    return {"chain": {"state": chain, "waiting": waiting, "insurer_balance": balance, "problem": problem}, "model": model}


@router.get("/products/{code}")
def product_farmers(code: str, officer: User = Depends(current_officer), db: Session = Depends(get_db)) -> dict:
    product = db.get(Product, code)
    if product is None:
        raise not_found("This policy")
    rows = list(db.scalars(select(Policy).join(Farmer, Farmer.user_id == Policy.farmer_id).where(Policy.product_code == code).order_by(Policy.number)))
    claims = {p: (n, o) for p, n, o in db.execute(select(Claim.policy_id, func.count(), func.count().filter(Claim.status.in_(OPEN))).group_by(Claim.policy_id))}
    shown = views.policies(db, rows)
    return {"product": views.product(product), "policies": [
        {**view, "farmer": views.farmer(row.farmer), "claims": claims.get(row.id, (0, 0))[0], "open_claims": claims.get(row.id, (0, 0))[1]}
        for row, view in zip(rows, shown)]}


@router.get("/farmers/{code}")
def farmer_page(code: str, officer: User = Depends(current_officer), db: Session = Depends(get_db)) -> dict:
    farmer = db.scalar(select(Farmer).where(Farmer.code == code))
    if farmer is None:
        raise not_found("This farmer")
    policies = list(db.scalars(select(Policy).where(Policy.farmer_id == farmer.user_id).order_by(Policy.number)))
    claims = db.scalars(select(Claim).where(Claim.farmer_id == farmer.user_id).order_by(Claim.submitted_at.desc()))
    return {"farmer": views.farmer(farmer, full_account=True), "plots": [views.plot(p) for p in farmer.plots],
            "policies": views.policies(db, policies), "claims": [views.claim_row(c) for c in claims]}


# ---------------------------------------------------------------- claims

@router.get("/claims")
def list_claims(status: Literal["pending", "approved", "rejected", "all"] = "pending", q: str = Query("", max_length=60), page: int = Query(1, ge=1, le=10_000),
                officer: User = Depends(current_officer), db: Session = Depends(get_db)) -> dict:
    size = 25
    query = select(Claim).join(User, User.id == Claim.farmer_id)
    if status == "pending":
        query = query.where(Claim.status.in_(OPEN))
    elif status != "all":
        query = query.where(Claim.status == status)
    if q.strip():
        like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(or_(Claim.code.ilike(like), User.name.ilike(like), User.login.ilike(like)))
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    page = min(page, max(1, -(-total // size)))              # the last claim of the last page may just have been decided
    # oldest first while waiting, newest first once decided
    order = (Claim.submitted_at.asc(), Claim.number) if status == "pending" else (Claim.submitted_at.desc(), Claim.number.desc())
    rows = db.scalars(query.order_by(*order).offset((page - 1) * size).limit(size)).all()
    return {"total": total, "page": page, "pages": max(1, -(-total // size)), "claims": [
        {**views.claim_row(c), "status": c.status, "farmer_name": c.farmer.user.name, "farmer_code": c.farmer.code, "village": c.farmer.village,
         "warnings": sum(x["status"] == "warning" for x in c.evidence_checks), "photos": sum(f.kind == "photo" for f in c.files),
         "trigger_percent": c.policy.trigger_bps / 100} for c in rows]}


def find_claim(db: Session, code: str) -> Claim:
    claim = db.scalar(select(Claim).where(Claim.code == code))
    if claim is None:
        raise not_found("This claim")
    return claim


@router.get("/claims/{code}")
def get_claim(code: str, officer: User = Depends(current_officer), db: Session = Depends(get_db)) -> dict:
    return views.claim_for_officer(db, find_claim(db, code))


@router.get("/claims/{code}/verify")
def verify(code: str, officer: User = Depends(current_officer), db: Session = Depends(get_db)) -> dict:
    return run_verify(db, find_claim(db, code))


def open_claim(db: Session, code: str) -> Claim:
    claim = rules.lock_claim(db, code)
    if claim.status != "pending":
        raise rules.already_decided(claim)
    return claim


@router.post("/claims/{code}/aerial", status_code=201)
def add_aerial(code: str, file: UploadFile = File(), image_type: str = Form(), client_key: Optional[uuid.UUID] = Form(None),
               officer: User = Depends(current_officer), db: Session = Depends(get_db)) -> dict:
    if find_claim(db, code).status != "pending":
        raise rules.already_decided(find_claim(db, code))
    store.check_space(db, officer.id)
    row = save_upload(db, file, "aerial", image_type, officer.id, client_key)      # slow part first, without holding the lock
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        store.remove_from_disk(row)
        row = db.scalar(select(ClaimFile).where(ClaimFile.client_key == client_key, ClaimFile.uploaded_by == officer.id))
        if row is None:
            raise not_found("This picture") from None
    try:
        claim = open_claim(db, code)
    except AppError:
        db.rollback()
        if row.claim_id is None:
            store.delete_file(db, row)
        raise
    if row.claim_id is None:
        row.claim_id = claim.id
        rules.evidence_changed(db, claim)
        rules.audit(db, officer.id, "aerial_added", claim, file=str(row.id))
        if claim.cause == "flood":
            rules.queue_scan(db, row, officer.id, None)
        db.commit()
    db.expire_all()
    return views.claim_for_officer(db, find_claim(db, code))


@router.post("/claims/{code}/scan", status_code=202)
def start_scan(code: str, form: schemas.OfficerScanForm, officer: User = Depends(current_officer), db: Session = Depends(get_db)) -> dict:
    claim = open_claim(db, code)
    if claim.cause != "flood":
        raise AppError(422, "manual_only", "The model measures flood only. This claim needs a manual assessment.")
    file = next((f for f in claim.files if f.id == form.file_id), None)
    if file is None:
        raise not_found("This picture")
    if rules.active_scan(claim):
        raise AppError(409, "scan_running", "A flood check is already running for this claim.")
    rules.queue_scan(db, file, officer.id, form.outline, form.ground_cm / 100 if form.ground_cm else None)
    rules.audit(db, officer.id, "scan_started", claim, file=str(file.id))
    db.commit()
    db.expire_all()
    return views.claim_for_officer(db, find_claim(db, code))


@router.post("/claims/{code}/scan/stop")
def stop_scan(code: str, officer: User = Depends(current_officer), db: Session = Depends(get_db)) -> dict:
    claim_id = find_claim(db, code).id
    for scan in db.scalars(select(Scan).where(Scan.claim_id == claim_id, Scan.state.in_(("queued", "running"))).with_for_update()):
        scan.state, scan.error, scan.finished_at = "failed", "Stopped by the officer.", security.now()
    db.commit()
    db.expire_all()
    return views.claim_for_officer(db, find_claim(db, code))


@router.post("/claims/{code}/approve")
def approve(code: str, form: schemas.ApproveForm, officer: User = Depends(current_officer), db: Session = Depends(get_db)) -> dict:
    balance = None
    try:
        chain = get_chain()
        if chain.attach(db):
            balance = chain.insurer_balance()
            if verify_claim(db, find_claim(db, code), chain)["state"] == "changed":
                raise AppError(409, "record_changed", "The stored data of this claim does not match the blockchain, so nothing can be paid. "
                               "Press Verify to see what was changed.")
    except ChainMismatch as exc:
        raise mismatch(exc) from exc
    except ChainDown:
        pass                         # the decision waits, and the same checks are made when the chain is back
    claim = rules.approve(db, officer, code, form.amount, form.seen, balance)
    return views.claim_for_officer(db, claim)


@router.post("/claims/{code}/record")
def record_again(code: str, officer: User = Depends(current_officer), db: Session = Depends(get_db)) -> dict:
    """The blockchain refused this claim or its new evidence. Try again after the cause was repaired."""
    rules.try_again(db, officer, rules.lock_claim(db, code))
    db.commit()
    db.expire_all()
    return views.claim_for_officer(db, find_claim(db, code))


@router.post("/claims/{code}/reject")
def reject(code: str, form: schemas.RejectForm, officer: User = Depends(current_officer), db: Session = Depends(get_db)) -> dict:
    return views.claim_for_officer(db, rules.reject(db, officer, code, form.reason_type, form.reason_text, form.seen))


# ---------------------------------------------------------------- pictures and notifications

@router.get("/files/{file_id}/{variant}")
def get_file(file_id: uuid.UUID, variant: str, officer: User = Depends(current_officer), db: Session = Depends(get_db)):
    return send_file(db.scalar(select(ClaimFile).where(ClaimFile.id == file_id, ClaimFile.claim_id.is_not(None))), variant)


@router.get("/scans/{scan_id}/{which}")
def get_scan_image(scan_id: uuid.UUID, which: str, officer: User = Depends(current_officer), db: Session = Depends(get_db)):
    return send_scan_image(db.scalar(select(Scan).where(Scan.id == scan_id, Scan.claim_id.is_not(None))), which)


@router.get("/notifications")
def notifications(officer: User = Depends(current_officer), db: Session = Depends(get_db)) -> dict:
    return notification_list(db, officer)


@router.post("/notifications/read", status_code=204)
def read_notifications(officer: User = Depends(current_officer), db: Session = Depends(get_db)) -> Response:
    return mark_read(db, officer)
