"""Farmer portal. Every query is limited to the farmer who is logged in."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import schemas, security, views
from ..catalog import STATES
from ..config import get_settings
from ..db import get_db
from ..errors import AppError, not_found
from ..models import ChainDeployment, Claim, ClaimFile, Farmer, Plot, Policy, Product, PushSubscription, Scan, User
from ..security import current_farmer
from ..services import claims as rules
from ..services import files as store
from ..services import push
from ..services.chain import ChainDown, ChainMismatch, farmer_wallet, get_chain
from ..services.verify import verify_claim
from .shared import as_utc, mark_read, notification_list, save_upload, send_file, send_scan_image

router = APIRouter(prefix="/api/farmer", dependencies=[Depends(security.require_app_header)])


def create_farmer(db: Session, *, name: str, phone: str, password: str, village: str, district: str, state: str, account_name: str,
                  account_number: str, bank_code: str, is_demo: bool = False) -> Farmer:
    user = User(role="farmer", login=phone, name=name, password_hash=security.hash_password(password), is_demo=is_demo)
    db.add(user)
    db.flush()
    db.execute(select(func.pg_advisory_xact_lock(func.hashtext("number:farmers"))))
    number = (db.scalar(select(func.max(Farmer.number))) or 0) + 1
    farmer = Farmer(user_id=user.id, number=number, code=f"FRM-{number:04d}", phone=phone, village=village, district=district, state=state,
                    account_name=account_name, account_number=account_number, bank_code=bank_code, wallet=farmer_wallet(number),
                    salt=security.make_salt())
    db.add(farmer)
    db.flush()
    db.refresh(user, ["farmer"])
    return farmer


# ---------------------------------------------------------------- account

@router.post("/register", status_code=201)
def register(form: schemas.RegisterForm, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    address = security.client_address(request)
    security.guard_register(db, address)
    if form.state not in STATES:
        raise AppError(422, "unknown_state", "Please choose your state from the list.", "state")
    taken = AppError(409, "phone_taken", "This phone number already has an account. Please log in instead.", "phone")
    if db.scalar(select(User.id).where(User.role == "farmer", User.login == form.phone)):
        security.note_attempt(db, "register", form.phone, address, False)
        db.commit()
        raise taken
    product = db.get(Product, form.product_code)
    if product is None:
        raise AppError(422, "unknown_product", "Please choose a policy.", "product_code")
    try:
        farmer = create_farmer(db, name=form.name, phone=form.phone, password=form.password, village=form.village, district=form.district,
                               state=form.state, account_name=form.account_name, account_number=form.account_number, bank_code=form.bank_code)
    except IntegrityError as exc:
        db.rollback()
        raise taken from exc
    plot = rules.add_plot(db, farmer, **plot_values(form.plot, farmer))
    rules.take_policy(db, farmer, plot, product)
    security.note_attempt(db, "register", form.phone, address, True)
    rules.audit(db, farmer.user_id, "registered")
    security.start_session(db, farmer.user, request, response)
    db.commit()
    return {"farmer": views.farmer(farmer)}


@router.post("/login")
def login(form: schemas.FarmerLogin, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    user = security.login(db, "farmer", form.phone, form.password, request, response)
    db.commit()
    return {"farmer": views.farmer(user.farmer)}


@router.post("/logout", status_code=204)
def logout(request: Request, db: Session = Depends(get_db)) -> Response:
    response = Response(status_code=204)
    security.end_session(db, "farmer", request, response)
    db.commit()
    return response


@router.get("/me")
def me(farmer: Farmer = Depends(current_farmer)) -> dict:
    return {"farmer": views.farmer(farmer)}


# ---------------------------------------------------------------- home, plots, policies

@router.get("/home")
def home(farmer: Farmer = Depends(current_farmer), db: Session = Depends(get_db)) -> dict:
    rows = list(db.scalars(select(Policy).where(Policy.farmer_id == farmer.user_id).order_by(Policy.end_date.desc(), Policy.number)))
    counts = dict(db.execute(select(Claim.status, func.count()).where(Claim.farmer_id == farmer.user_id).group_by(Claim.status)).all())
    return {
        "farmer": views.farmer(farmer), "plots": [views.plot(p) for p in farmer.plots], "policies": views.policies(db, rows),
        "claims": {"pending": counts.get("pending", 0) + counts.get("processing", 0), "approved": counts.get("approved", 0),
                   "rejected": counts.get("rejected", 0)},
    }


def plot_values(form: schemas.PlotForm, farmer: Farmer) -> dict:
    return dict(name=form.name, survey_number=form.survey_number, crop=form.crop, area_ares=max(1, round(form.area_hectares * 100)),
                village=form.village or farmer.village, latitude=form.latitude, longitude=form.longitude)


@router.post("/plots", status_code=201)
def add_plot(form: schemas.PlotForm, farmer: Farmer = Depends(current_farmer), db: Session = Depends(get_db)) -> dict:
    if len(farmer.plots) >= 50:
        raise AppError(422, "too_many_plots", "You can add at most 50 fields.")
    db.execute(select(Farmer.user_id).where(Farmer.user_id == farmer.user_id).with_for_update())
    values = plot_values(form, farmer)
    # the same field again within a few minutes: a second tap, or the first answer got lost on the way
    plot = db.scalar(select(Plot).where(Plot.farmer_id == farmer.user_id, Plot.created_at > security.now() - dt.timedelta(minutes=10),
                                        *(getattr(Plot, k).is_(None) if v is None else getattr(Plot, k) == v for k, v in values.items())))
    plot = plot or rules.add_plot(db, farmer, **values)
    db.commit()
    return views.plot(plot)


@router.post("/policies", status_code=201)
def take_policy(form: schemas.PolicyForm, farmer: Farmer = Depends(current_farmer), db: Session = Depends(get_db)) -> dict:
    plot = db.scalar(select(Plot).where(Plot.id == form.plot_id, Plot.farmer_id == farmer.user_id).with_for_update())
    product = db.get(Product, form.product_code)
    if plot is None or product is None:
        raise AppError(422, "unknown_choice", "Please choose one of your fields and a policy.")
    policy = rules.take_policy(db, farmer, plot, product)
    db.commit()
    return views.policies(db, [policy])[0]


# ---------------------------------------------------------------- photos and flood scans

def own_file(db: Session, farmer: Farmer, file_id: uuid.UUID) -> ClaimFile:
    """Files the farmer uploaded, and files an officer added to one of the farmer's claims."""
    file = db.scalar(select(ClaimFile).outerjoin(Claim, Claim.id == ClaimFile.claim_id).where(
        ClaimFile.id == file_id, (ClaimFile.uploaded_by == farmer.user_id) | (Claim.farmer_id == farmer.user_id)))
    if file is None:
        raise not_found("This picture")
    return file


def own_scan(db: Session, farmer: Farmer, scan_id: uuid.UUID) -> Scan:
    scan = db.get(Scan, scan_id)
    if scan is None:
        raise not_found("This flood check")
    own_file(db, farmer, scan.file_id)
    return scan


@router.post("/files", status_code=201)
def upload(file: UploadFile = File(), kind: str = Form(), image_type: Optional[str] = Form(None), client_key: Optional[uuid.UUID] = Form(None),
           farmer: Farmer = Depends(current_farmer), db: Session = Depends(get_db)) -> dict:
    user_id = farmer.user_id
    store.check_space(db, user_id)
    row = save_upload(db, file, kind, image_type, user_id, client_key)
    try:
        db.commit()
    except IntegrityError:                    # the same upload arrived twice at the same moment
        db.rollback()
        store.remove_from_disk(row)
        row = db.scalar(select(ClaimFile).where(ClaimFile.client_key == client_key, ClaimFile.uploaded_by == user_id))
        if row is None:
            raise not_found("This picture") from None
    return views.file(row, "farmer")


@router.delete("/files/{file_id}", status_code=204)
def remove_file(file_id: uuid.UUID, farmer: Farmer = Depends(current_farmer), db: Session = Depends(get_db)) -> Response:
    file = db.scalar(select(ClaimFile).where(ClaimFile.id == file_id, ClaimFile.uploaded_by == farmer.user_id).with_for_update())
    if file is None:
        return Response(status_code=204)
    if file.claim_id:
        raise AppError(409, "file_in_claim", "This picture belongs to a claim that was already sent.")
    store.delete_file(db, file)
    return Response(status_code=204)


@router.get("/files/{file_id}/{variant}")
def get_file(file_id: uuid.UUID, variant: str, farmer: Farmer = Depends(current_farmer), db: Session = Depends(get_db)):
    return send_file(own_file(db, farmer, file_id), variant)


@router.post("/files/{file_id}/scan", status_code=202)
def start_scan(file_id: uuid.UUID, form: schemas.ScanForm, farmer: Farmer = Depends(current_farmer), db: Session = Depends(get_db)) -> dict:
    file = own_file(db, farmer, file_id)
    if file.claim_id:
        raise AppError(409, "claim_sent", "This claim was already sent. The insurance officer can run another check.")
    recent = db.scalar(select(func.count()).select_from(Scan).where(Scan.requested_by == farmer.user_id, Scan.created_at > security.now() - dt.timedelta(hours=1)))
    if (recent or 0) >= 20:
        raise AppError(429, "too_many_scans", "You started many flood checks. Please wait a little.")
    scan = rules.queue_scan(db, file, farmer.user_id, form.outline)
    db.commit()
    return views.scan(scan, "farmer")


@router.get("/scans/{scan_id}")
def get_scan(scan_id: uuid.UUID, farmer: Farmer = Depends(current_farmer), db: Session = Depends(get_db)) -> dict:
    return views.scan(own_scan(db, farmer, scan_id), "farmer")


@router.get("/scans/{scan_id}/{which}")
def get_scan_image(scan_id: uuid.UUID, which: str, farmer: Farmer = Depends(current_farmer), db: Session = Depends(get_db)):
    return send_scan_image(own_scan(db, farmer, scan_id), which)


# ---------------------------------------------------------------- claims

def own_claim(db: Session, farmer: Farmer, code: str) -> Claim:
    claim = db.scalar(select(Claim).where(Claim.code == code, Claim.farmer_id == farmer.user_id))
    if claim is None:
        raise not_found("This claim")
    return claim


@router.post("/claims", status_code=201)
def send_claim(form: schemas.ClaimForm, farmer: Farmer = Depends(current_farmer), db: Session = Depends(get_db)) -> dict:
    claim = rules.submit_claim(
        db, farmer, key=form.key, policy_id=form.policy_id, crop=form.crop, cause=form.cause, damage_at=as_utc(form.damage_at),
        description=form.description, file_ids=form.files, previous_code=form.previous_code)
    return views.claim_detail(db, claim, "farmer")


@router.get("/claims")
def list_claims(farmer: Farmer = Depends(current_farmer), db: Session = Depends(get_db)) -> dict:
    rows = db.scalars(select(Claim).where(Claim.farmer_id == farmer.user_id).order_by(Claim.submitted_at.desc(), Claim.number.desc()))
    return {"claims": [views.claim_row(c) for c in rows]}


@router.get("/claims/{code}")
def get_claim(code: str, farmer: Farmer = Depends(current_farmer), db: Session = Depends(get_db)) -> dict:
    return views.claim_detail(db, own_claim(db, farmer, code), "farmer")


@router.get("/claims/{code}/verify")
def verify(code: str, farmer: Farmer = Depends(current_farmer), db: Session = Depends(get_db)) -> dict:
    return run_verify(db, own_claim(db, farmer, code), for_farmer=True)


def run_verify(db: Session, claim: Claim, for_farmer: bool = False) -> dict:
    chain = get_chain()
    try:
        if not chain.attach(db):
            raise ChainDown("not deployed yet")
        chain.check_same(db, db.get(ChainDeployment, 1))
        return verify_claim(db, claim, chain, for_farmer)
    except ChainMismatch as exc:
        raise mismatch(exc) from exc
    except ChainDown as exc:
        raise AppError(503, "chain_down", "The blockchain cannot be reached right now. Please try again in a moment.") from exc


def mismatch(exc: ChainMismatch) -> AppError:
    return AppError(503, "chain_mismatch", f"Nothing can be compared or recorded right now. {exc}")


# ---------------------------------------------------------------- notifications

@router.get("/notifications")
def notifications(farmer: Farmer = Depends(current_farmer), db: Session = Depends(get_db)) -> dict:
    return notification_list(db, farmer.user)


@router.post("/notifications/read", status_code=204)
def read_notifications(farmer: Farmer = Depends(current_farmer), db: Session = Depends(get_db)) -> Response:
    return mark_read(db, farmer.user)


@router.get("/push/key")
def push_key(farmer: Farmer = Depends(current_farmer)) -> dict:
    return {"key": push.public_key()}


@router.post("/push", status_code=204)
def subscribe(form: schemas.PushForm, farmer: Farmer = Depends(current_farmer), db: Session = Depends(get_db)) -> Response:
    if not {"p256dh", "auth"} <= form.keys.keys():
        raise AppError(422, "bad_subscription", "This browser sent an incomplete notification address.")
    if not push.allowed(form.endpoint):
        raise AppError(422, "unknown_push_service", "Notifications from this browser are not supported. Please use Chrome, Edge, Firefox or Safari.")
    db.execute(delete(PushSubscription).where(PushSubscription.endpoint == form.endpoint))   # the phone may have changed hands
    db.add(PushSubscription(user_id=farmer.user_id, endpoint=form.endpoint, keys=form.keys))
    db.flush()
    devices = db.scalars(select(PushSubscription).where(PushSubscription.user_id == farmer.user_id).order_by(PushSubscription.created_at.desc())).all()
    for old in devices[get_settings().max_push_devices:]:
        db.delete(old)
    db.commit()
    return Response(status_code=204)


@router.post("/push/remove", status_code=204)
def unsubscribe(form: schemas.EndpointForm, farmer: Farmer = Depends(current_farmer), db: Session = Depends(get_db)) -> Response:
    db.execute(delete(PushSubscription).where(PushSubscription.endpoint == form.endpoint, PushSubscription.user_id == farmer.user_id))
    db.commit()
    return Response(status_code=204)
