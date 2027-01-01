"""The rules of a claim: sending, evidence, decisions, and what goes on the blockchain."""

from __future__ import annotations

import datetime as dt
import math
import secrets
import uuid
from typing import Any, Iterable, Optional

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import hashes
from ..catalog import CAUSES, CROPS, REASONS, rupees
from ..config import IST, get_settings
from ..errors import AppError, not_found
from ..models import (
    AuditEntry, ChainJob, Claim, ClaimFile, Decision, Farmer, Notification, Plot, Policy, Product, Scan, User,
)
from ..security import now
from .evidence import Evidence, iso, latest_scan  # noqa: F401 - used by the other modules through this one

LATE_AFTER_DAYS = 14
FAR_FROM_FIELD_KM = 3.0


# ---------------------------------------------------------------- small helpers

def today() -> dt.date:
    return dt.datetime.now(IST).date()


def next_number(db: Session, model) -> int:
    """Next running number. The advisory lock stops two requests from taking the same one."""
    db.execute(select(func.pg_advisory_xact_lock(func.hashtext("number:" + model.__tablename__))))
    return (db.scalar(select(func.max(model.number))) or 0) + 1


def audit(db: Session, user_id: Optional[uuid.UUID], action: str, claim: Optional[Claim] = None, **details) -> None:
    db.add(AuditEntry(user_id=user_id, action=action, claim_id=claim.id if claim else None, details=details))


def notify(db: Session, user_id: uuid.UUID, kind: str, title: str, body: str, claim: Optional[Claim] = None) -> None:
    db.add(Notification(user_id=user_id, kind=kind, title=title, body=body, claim_id=claim.id if claim else None))


def policy_start(policy: Policy) -> dt.datetime:
    return dt.datetime.combine(policy.start_date, dt.time.min, IST)


def policy_end(policy: Policy) -> dt.datetime:
    return dt.datetime.combine(policy.end_date, dt.time(23, 59, 59), IST)


def committed(db: Session, policy: Policy) -> int:
    """Paise already paid from this policy or about to be. This is what the limit is checked against."""
    return int(db.scalar(
        select(func.coalesce(func.sum(Decision.amount), 0)).join(Claim, Claim.id == Decision.claim_id)
        .where(Claim.policy_id == policy.id, Decision.kind == "approve")) or 0)


def remaining(db: Session, policy: Policy) -> int:
    return policy.sum_insured - committed(db, policy)


# ---------------------------------------------------------------- plots and policies

def add_plot(db: Session, farmer: Farmer, *, name: str, survey_number: str, crop: str, area_ares: int, village: str,
             latitude: Optional[float], longitude: Optional[float]) -> Plot:
    if crop not in CROPS:
        raise AppError(422, "unknown_crop", "Please choose a crop from the list.", "crop")
    number = next_number(db, Plot)
    plot = Plot(number=number, code=f"FLD-{number:04d}", farmer_id=farmer.user_id, name=name, survey_number=survey_number,
                crop=crop, area_ares=area_ares, village=village, latitude=latitude, longitude=longitude)
    db.add(plot)
    db.flush()
    return plot


def take_policy(db: Session, farmer: Farmer, plot: Plot, product: Product, start: Optional[dt.date] = None) -> Policy:
    start = start or today()
    if plot.crop not in product.crops:
        raise AppError(422, "crop_not_covered", f"{product.name} does not cover {CROPS[plot.crop]}. Please choose another policy.", "product_code")
    clash = db.scalar(select(Policy).where(
        Policy.plot_id == plot.id, Policy.product_code == product.code, Policy.end_date >= start))
    if clash:
        raise AppError(409, "policy_exists", f"This field already has {product.name} until {clash.end_date:%d %b %Y}.", "product_code")
    number = next_number(db, Policy)
    policy = Policy(
        number=number, code=f"PLC-{start.year}-{number:04d}", product_code=product.code, farmer_id=farmer.user_id, plot_id=plot.id,
        sum_insured=product.cover_per_hectare * plot.area_ares // 100, premium=product.premium_per_hectare * plot.area_ares // 100,
        trigger_bps=product.trigger_bps, start_date=start, end_date=start + dt.timedelta(days=product.duration_days - 1))
    db.add(policy)
    db.flush()
    db.add(ChainJob(kind="policy", policy_id=policy.id))
    return policy


# ---------------------------------------------------------------- evidence

def active_scan(claim: Claim) -> Optional[Scan]:
    return next((s for s in claim.scans if s.state in ("queued", "running")), None)


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(a))


def evidence_checks(db: Session, claim: Claim, files: Iterable[ClaimFile], scan: Optional[Scan]) -> list[dict[str, Any]]:
    """Automatic checks that point the officer to things worth a second look. They decide nothing."""
    checks: list[dict[str, Any]] = []

    def add(code: str, status: str, title: str, detail: str) -> None:
        checks.append({"code": code, "status": status, "title": title, "detail": detail})

    policy, product, plot = claim.policy, claim.policy.product, claim.plot
    files = list(files)
    photos = [f for f in files if f.kind == "photo"]
    if policy.created_at and policy.start_date == policy.created_at.astimezone(IST).date() and claim.damage_at < policy.created_at:
        add("before_policy", "warning", "Damage before the policy was taken",
            f"The policy was taken on {policy.created_at.astimezone(IST):%d %b %Y at %I:%M %p}, after the damage on the same day.")
    else:
        add("in_cover", "ok", "Policy was active", f"The damage date is inside {policy.start_date:%d %b %Y} to {policy.end_date:%d %b %Y}.")
    if claim.cause in product.causes:
        add("cause", "ok", "Cause is covered", f"{product.name} covers {CAUSES[claim.cause].lower()}.")
    else:
        add("cause", "warning", "Cause is not covered", f"{product.name} does not list {CAUSES[claim.cause].lower()}.")
    if claim.crop == plot.crop:
        add("crop", "ok", "Crop matches the field", f"The field is registered with {CROPS[plot.crop].lower()}.")
    else:
        add("crop", "warning", "Different crop", f"The claim says {CROPS[claim.crop].lower()}, the field is registered with {CROPS[plot.crop].lower()}.")

    days = ((claim.submitted_at or now()) - claim.damage_at).days
    if days > LATE_AFTER_DAYS:
        add("late", "warning", "Sent late", f"The claim was sent {days} days after the damage.")
    else:
        add("late", "ok", "Sent in time", "Sent on the day of the damage." if days <= 0 else f"Sent {days} day{'s' if days != 1 else ''} after the damage.")

    dated = [f for f in photos if f.taken_at]
    if dated:
        early = [f for f in dated if f.taken_at.astimezone(IST).date() < claim.damage_date]
        if early:
            add("photo_date", "warning", "Photo older than the damage",
                f"{len(early)} of {len(photos)} photos were taken before the damage date, the oldest on {min(f.taken_at for f in early).astimezone(IST):%d %b %Y}.")
        else:
            add("photo_date", "ok", "Photo dates fit", f"{len(dated)} of {len(photos)} photos carry a date on or after the damage date.")
    else:
        add("photo_date", "info", "No photo dates", "The photos do not carry a date, so it cannot be checked.")

    placed = [f for f in files if f.latitude is not None]
    if placed and plot.latitude is not None:
        far = max(distance_km(f.latitude, f.longitude, plot.latitude, plot.longitude) for f in placed)
        if far > FAR_FROM_FIELD_KM:
            add("photo_place", "warning", "Taken away from the field", f"A photo was taken about {far:.0f} km from the registered field.")
        else:
            add("photo_place", "ok", "Taken near the field", f"{len(placed)} of {len(files)} pictures carry a location within {FAR_FROM_FIELD_KM:.0f} km of the field.")
    else:
        add("photo_place", "info", "No photo location", "The photos or the field do not carry a location, so it cannot be checked.")

    related = {claim.id}
    earlier = claim.previous
    while earlier is not None:
        related.add(earlier.id)
        earlier = earlier.previous
    repeats = db.execute(
        select(Claim.code).join(ClaimFile, ClaimFile.claim_id == Claim.id)
        .where(ClaimFile.sha256.in_([f.sha256 for f in files]), Claim.id.not_in(related)).distinct()
    ).scalars().all() if files else []
    if repeats:
        add("reused", "warning", "Same picture in another claim", "Also used in " + ", ".join(sorted(repeats)) + ".")
    else:
        add("reused", "ok", "Pictures are new", "None of the pictures appear in another claim.")

    for file in files:
        if wrong_type(file):
            add("image_type", "warning", "Image type may be wrong",
                f"The aerial image was marked as {file.image_type}, but it does not look like it. A flood percentage from it may be meaningless.")
    if claim.cause == "flood" and scan is not None:
        for note in ((scan.result or {}).get("quality") or {}).get("flags", []):
            if note["code"] == "type_mismatch" and any(wrong_type(f) for f in files):
                continue                                                    # said above already
            add("model_" + note["code"], "warning" if note["severity"] == "review" else "info", "Flood model note", note["message"])
        if claim.crop == "paddy":
            add("paddy", "info", "Paddy normally holds water", "Standing water in a paddy field is not always flood damage. Please check the photos too.")
    return checks


def refresh_evidence(db: Session, claim: Claim) -> bool:
    """Recalculate everything that depends on the files and scans. True if the chain record must change."""
    db.flush()
    db.expire(claim, ["files", "scans"])
    before = (claim.photos_hash, claim.details_hash, claim.damage_bps)
    evidence = Evidence(claim)
    claim.damage_bps, claim.photos_hash, claim.details_hash = evidence.damage_bps, evidence.photos_hash(), evidence.details_hash()
    claim.evidence_checks = current_checks(db, claim)
    return before != (claim.photos_hash, claim.details_hash, claim.damage_bps)


def current_checks(db: Session, claim: Claim) -> list[dict[str, Any]]:
    return evidence_checks(db, claim, claim.files, latest_scan(claim) if claim.cause == "flood" else None)


def wrong_type(file: ClaimFile) -> bool:
    return file.kind == "aerial" and file.looks_like is not None and file.looks_like != file.image_type


def evidence_changed(db: Session, claim: Claim) -> None:
    """The worker compares the rows with the blockchain before it writes the new fingerprints there."""
    if refresh_evidence(db, claim) and claim.status == "pending" and claim.chain_state != "failed":      # "Record again" sends everything together
        db.add(ChainJob(kind="evidence", claim_id=claim.id))


def try_again(db: Session, officer: User, claim: Claim) -> None:
    """The blockchain refused a record earlier. Put it back in the queue, after the cause was repaired."""
    if claim.chain_state == "failed":
        requeue_policy(db, claim.policy)
        claim.chain_state = "waiting"
        db.add(ChainJob(kind="claim", claim_id=claim.id))
    elif claim.status == "pending" and failed_evidence(db, claim):
        refresh_evidence(db, claim)
        db.add(ChainJob(kind="evidence", claim_id=claim.id))
    else:
        raise AppError(409, "nothing_to_repeat", "Everything of this claim is already on the blockchain or on its way.")
    audit(db, officer.id, "record_again", claim)


def failed_evidence(db: Session, claim: Claim) -> Optional[ChainJob]:
    last = db.scalar(select(ChainJob).where(ChainJob.claim_id == claim.id, ChainJob.kind == "evidence").order_by(ChainJob.id.desc()).limit(1))
    return last if last and last.state == "failed" else None


def requeue_policy(db: Session, policy: Policy) -> None:
    if policy.chain_state == "failed":
        policy.chain_state = "waiting"
        db.add(ChainJob(kind="policy", policy_id=policy.id))


# ---------------------------------------------------------------- scans

def queue_scan(db: Session, file: ClaimFile, user_id: uuid.UUID, outline: Optional[list], gsd_m: Optional[float] = None) -> Scan:
    if file.kind != "aerial":
        raise AppError(422, "not_aerial", "Only a picture taken from above can be checked for flood.")
    running = db.scalar(select(Scan).where(Scan.file_id == file.id, Scan.state.in_(("queued", "running"))))
    if running:
        return running
    scan = Scan(file_id=file.id, claim_id=file.claim_id, requested_by=user_id, outline=outline, gsd_m=gsd_m)
    try:
        with db.begin_nested():
            db.add(scan)
    except IntegrityError:
        running = db.scalar(select(Scan).where(Scan.file_id == file.id, Scan.state.in_(("queued", "running"))))
        if running is None:
            raise
        return running
    return scan


# ---------------------------------------------------------------- sending a claim

def submit_claim(db: Session, farmer: Farmer, *, key: uuid.UUID, policy_id: uuid.UUID, crop: str, cause: str,
                 damage_at: dt.datetime, description: str, file_ids: list[uuid.UUID], previous_code: Optional[str]) -> Claim:
    # Lock first, then look: a double tap waits here and then finds the claim the first tap made.
    policy = db.scalar(select(Policy).where(Policy.id == policy_id, Policy.farmer_id == farmer.user_id).with_for_update())
    again = db.scalar(select(Claim).where(Claim.idempotency_key == key))
    if again:
        if again.farmer_id != farmer.user_id:
            raise not_found("This claim")
        if not same_claim(db, again, policy_id, crop, cause, damage_at, description, file_ids, previous_code):
            raise AppError(409, "already_sent", f"This claim was already sent as {again.code}. What you changed after that was not included.", claim=again.code)
        return again
    if policy is None:
        raise AppError(422, "unknown_policy", "Please choose one of your policies.", "policy_id")
    if crop not in CROPS:
        raise AppError(422, "unknown_crop", "Please choose a crop from the list.", "crop")
    if cause not in CAUSES:
        raise AppError(422, "unknown_cause", "Please choose what caused the damage.", "cause")

    moment = now()
    if damage_at > moment:
        raise AppError(422, "future_date", "The damage date cannot be in the future.", "damage_at")
    if damage_at < policy_start(policy) or damage_at > policy_end(policy):
        raise AppError(422, "outside_cover",
                       f"This policy covers damage from {policy.start_date:%d %b %Y} to {policy.end_date:%d %b %Y}. Please check the date.", "damage_at")
    window = get_settings().claim_window_days
    if moment > policy_end(policy) + dt.timedelta(days=window):
        raise AppError(422, "policy_expired", f"This policy ended on {policy.end_date:%d %b %Y}. Claims were possible for {window} days after that.", "policy_id")

    previous = None
    if previous_code:
        previous = db.scalar(select(Claim).where(Claim.code == previous_code, Claim.farmer_id == farmer.user_id).with_for_update())
        if previous is None:
            raise not_found("The earlier claim")
        if previous.status != "rejected":
            raise AppError(409, "not_rejected", "Only a rejected claim can be corrected and sent again.")
        newer = db.scalar(select(Claim.code).where(Claim.previous_claim_id == previous.id))
        if newer:
            raise AppError(409, "already_corrected", f"This claim was already corrected and sent again as {newer}.", claim=newer)

    ids = list(dict.fromkeys(file_ids))
    # the farmer's own new pictures, and everything that belongs to the claim being corrected (also what the officer added)
    unused = and_(ClaimFile.uploaded_by == farmer.user_id, ClaimFile.claim_id.is_(None))
    usable = or_(unused, ClaimFile.claim_id == previous.id) if previous else unused
    own = list(db.scalars(select(ClaimFile).where(ClaimFile.id.in_(ids), usable).with_for_update()))
    if len(own) != len(ids):
        raise AppError(422, "file_missing", "A picture is no longer on the server. Please add it again.", "files",
                       missing=[str(i) for i in ids if i not in {f.id for f in own}])
    if not any(f.kind == "photo" for f in own):
        raise AppError(422, "photo_needed", "Please add at least one photo of the damage.", "files")
    if sum(f.kind == "photo" for f in own) > get_settings().max_photos:
        raise AppError(422, "too_many_photos", f"Please add at most {get_settings().max_photos} photos.", "files")
    if sum(f.kind == "aerial" for f in own) > 1:
        raise AppError(422, "one_aerial", "Please add only one aerial image.", "files")

    number = next_number(db, Claim)
    claim = Claim(
        number=number, code=f"CLM-{today().year}-{number:06d}", farmer_id=farmer.user_id, policy_id=policy.id, plot_id=policy.plot_id,
        previous_claim_id=previous.id if previous else None, crop=crop, cause=cause, damage_at=damage_at,
        damage_date=damage_at.astimezone(IST).date(), description=description, account_name=farmer.account_name,
        account_number=farmer.account_number, bank_code=farmer.bank_code, photos_hash="", account_hash="", details_hash="",
        idempotency_key=key, submitted_at=moment)
    db.add(claim)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        name = str(getattr(getattr(exc.orig, "diag", None), "constraint_name", "") or "")
        if "idempotency" in name:
            return submit_claim(db, farmer, key=key, policy_id=policy_id, crop=crop, cause=cause, damage_at=damage_at,
                                description=description, file_ids=file_ids, previous_code=previous_code)
        if name == "uq_claim_field_day":
            raise duplicate(db, policy, damage_at) from exc
        if "previous" in name:
            raise AppError(409, "already_corrected", "This claim was already corrected and sent again.") from exc
        raise

    for file in own:
        if file.claim_id:                     # a photo kept from the rejected claim: the old claim keeps its own row
            attach_copy(db, file, claim)
        else:
            file.claim_id = claim.id
            for scan in db.scalars(select(Scan).where(Scan.file_id == file.id).with_for_update()):
                scan.claim_id = claim.id
    if cause == "flood":                      # an aerial image of a flood is always checked, even if the app did not ask for it
        db.flush()
        for image in db.scalars(select(ClaimFile).where(ClaimFile.claim_id == claim.id, ClaimFile.kind == "aerial")).all():
            if not db.scalar(select(Scan.id).where(Scan.file_id == image.id).limit(1)):
                queue_scan(db, image, farmer.user_id, None)
    claim.account_hash = hashes.account_hash(farmer.salt, claim.account_name, claim.account_number, claim.bank_code)
    refresh_evidence(db, claim)
    requeue_policy(db, policy)
    db.add(ChainJob(kind="claim", claim_id=claim.id))
    audit(db, farmer.user_id, "claim_sent", claim, previous=previous.code if previous else None)
    db.commit()
    return claim


def same_claim(db: Session, claim: Claim, policy_id: uuid.UUID, crop: str, cause: str, damage_at: dt.datetime, description: str,
               file_ids: list[uuid.UUID], previous_code: Optional[str]) -> bool:
    """Is a repeated request really the same claim, or did the farmer change something in between?"""
    asked = {f.source_id or f.id for f in db.scalars(select(ClaimFile).where(ClaimFile.id.in_(file_ids)))}
    sent = {f.source_id or f.id for f in claim.files if f.uploaded_by == claim.farmer_id or f.source_id}
    return (claim.policy_id, claim.crop, claim.cause, claim.damage_at, claim.description, claim.previous.code if claim.previous else None, sent) == (
        policy_id, crop, cause, damage_at, description, previous_code or None, asked)


def attach_copy(db: Session, file: ClaimFile, claim: Claim) -> None:
    """Reuse an earlier picture (same stored file) in a corrected claim, together with its finished scan."""
    copy = ClaimFile(**{c.key: getattr(file, c.key) for c in ClaimFile.__table__.columns
                        if c.key not in ("id", "claim_id", "client_key", "created_at", "source_id")}, claim_id=claim.id, source_id=file.source_id or file.id)
    db.add(copy)
    db.flush()
    scan = db.scalar(select(Scan).where(Scan.file_id == file.id, Scan.state == "done").order_by(Scan.finished_at.desc()).limit(1))
    if scan:
        db.add(Scan(file_id=copy.id, claim_id=claim.id, requested_by=scan.requested_by, outline=scan.outline, gsd_m=scan.gsd_m, state="done", progress=1.0,
                    flood_bps=scan.flood_bps, result=scan.result, finished_at=scan.finished_at, source_id=scan.source_id or scan.id))


def duplicate(db: Session, policy: Policy, damage_at: dt.datetime) -> AppError:
    other = db.scalar(select(Claim.code).where(
        Claim.plot_id == policy.plot_id, Claim.damage_date == damage_at.astimezone(IST).date(), Claim.status != "rejected"))
    return AppError(409, "duplicate_claim", f"You already sent a claim for this field and date{': ' + other if other else ''}.", "damage_at", claim=other)


# ---------------------------------------------------------------- decisions

def lock_claim(db: Session, code: str) -> Claim:
    """Lock the claim row and read it fresh, so two officers can never both see it as pending."""
    claim = db.scalar(select(Claim).where(Claim.code == code).with_for_update().execution_options(populate_existing=True))
    if claim is None:
        raise not_found("This claim")
    db.expire(claim, ["decision", "files", "scans"])
    return claim


def _check_decidable(claim: Claim, seen: Optional[str]) -> None:
    if claim.chain_state == "failed":
        raise AppError(409, "not_on_chain", "This claim could not be recorded on the blockchain, so it cannot be decided.")
    if active_scan(claim):
        raise AppError(409, "scan_running", "The flood check is still running. Wait for it to finish, or stop it first.")
    if seen and seen != evidence_version(claim):
        raise AppError(409, "evidence_changed", "New evidence arrived while you were looking at this claim. Please check it again.")


def evidence_version(claim: Claim) -> str:
    return claim.details_hash[2:18] + claim.photos_hash[2:18]


def already_decided(claim: Claim) -> AppError:
    d = claim.decision
    word = {"approve": "approved", "reject": "rejected"}.get(d.kind if d else "", "decided")
    who = f" by {d.officer.name}" if d else ""
    return AppError(409, "already_decided", f"This claim was already {word}{who}.")


def transaction_number(db: Session, claim: Claim) -> str:
    return f"TXN{dt.datetime.now(IST):%Y%m%d}{claim.number:05d}{secrets.randbelow(10_000):04d}"


def same_again(claim: Claim, officer: User, **decision) -> bool:
    """A double click sends the same decision twice. The second one just gets the first one's result."""
    d = claim.decision
    return (d is not None and now() - d.created_at < dt.timedelta(minutes=2)
            and d.officer_id == officer.id and all(getattr(d, name) == value for name, value in decision.items()))


def approve(db: Session, officer: User, code: str, amount: int, seen: Optional[str], insurer_balance: Optional[int]) -> Claim:
    claim = lock_claim(db, code)
    if claim.status != "pending":
        if same_again(claim, officer, kind="approve", amount=amount):
            return claim
        raise already_decided(claim)
    _check_decidable(claim, seen)
    policy = db.scalar(select(Policy).where(Policy.id == claim.policy_id).with_for_update())
    left = remaining(db, policy)
    if amount <= 0:
        raise AppError(422, "bad_amount", "Please enter an amount above zero.", "amount")
    if amount > left:
        raise AppError(422, "above_coverage", f"The amount is above the remaining coverage of {rupees(left)}.", "amount", remaining=left)
    if insurer_balance is not None and amount > insurer_balance:
        raise AppError(409, "insurer_balance", f"The insurer's account has only {rupees(insurer_balance)} left, so this payment is not possible.", "amount")
    db.add(Decision(claim_id=claim.id, officer_id=officer.id, kind="approve", amount=amount, transaction_number=transaction_number(db, claim)))
    return _queue_decision(db, claim, officer, "approve", amount=amount)


def reject(db: Session, officer: User, code: str, reason_type: str, reason_text: str, seen: Optional[str]) -> Claim:
    if reason_type not in REASONS:
        raise AppError(422, "reason_needed", "Please choose a reason.", "reason_type")
    if len(reason_text.strip()) < 5:
        raise AppError(422, "reason_needed", "Please explain the reason so the farmer understands it.", "reason_text")
    text = reason_text.strip()
    claim = lock_claim(db, code)
    if claim.status != "pending":
        if same_again(claim, officer, kind="reject", reason_type=reason_type, reason_text=text):
            return claim
        raise already_decided(claim)
    _check_decidable(claim, seen)
    db.add(Decision(claim_id=claim.id, officer_id=officer.id, kind="reject", reason_type=reason_type, reason_text=text,
                    reason_hash=hashes.reason_hash(claim.farmer.salt, claim.code, text)))
    return _queue_decision(db, claim, officer, "reject", reason_type=reason_type)


def _queue_decision(db: Session, claim: Claim, officer: User, kind: str, **details) -> Claim:
    claim.status = "processing"
    try:
        db.flush()
    except IntegrityError as exc:            # the database itself allows one decision per claim
        db.rollback()
        raise AppError(409, "already_decided", "This claim was already decided.") from exc
    decision = db.scalar(select(Decision).where(Decision.claim_id == claim.id))
    db.add(ChainJob(kind=kind, claim_id=claim.id, decision_id=decision.id))
    audit(db, officer.id, kind, claim, **details)
    db.commit()
    db.refresh(claim)
    return claim
