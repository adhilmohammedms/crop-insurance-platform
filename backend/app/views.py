"""How rows are shown to the two portals. Farmers and officers get different details."""

from __future__ import annotations

import datetime as dt
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .catalog import CAUSES, CROPS, REASONS
from .config import IST
from .models import BankTransaction, ChainJob, Claim, ClaimFile, Decision, Farmer, Plot, Policy, Product, Scan
from .services import claims as rules


def stamp(moment: Optional[dt.datetime]) -> Optional[str]:
    return moment.astimezone(IST).isoformat(timespec="seconds") if moment else None


def product(p: Product) -> dict:
    return {
        "code": p.code, "name": p.name, "summary": p.summary, "causes": p.causes, "crops": p.crops,
        "cover_per_hectare": p.cover_per_hectare, "premium_per_hectare": p.premium_per_hectare,
        "trigger_percent": p.trigger_bps / 100, "duration_days": p.duration_days,
    }


def plot(p: Plot) -> dict:
    return {
        "id": str(p.id), "code": p.code, "name": p.name, "survey_number": p.survey_number, "crop": p.crop,
        "area_hectares": p.area_ares / 100, "village": p.village, "latitude": p.latitude, "longitude": p.longitude,
    }


def farmer(f: Farmer, full_account: bool = False) -> dict:
    return {
        "id": str(f.user_id), "code": f.code, "name": f.user.name, "phone": f.phone, "village": f.village, "district": f.district,
        "state": f.state, "account_name": f.account_name, "bank_code": f.bank_code,
        "account_number": f.account_number if full_account else "•••• " + f.account_number[-4:],
    }


def policy_status(p: Policy) -> str:
    day = rules.today()
    return "upcoming" if day < p.start_date else "ended" if day > p.end_date else "active"


def policy(p: Policy, used: int) -> dict:
    return {
        "id": str(p.id), "code": p.code, "product": product(p.product), "plot": plot(p.plot), "sum_insured": p.sum_insured,
        "premium": p.premium, "used": used, "remaining": p.sum_insured - used, "trigger_percent": p.trigger_bps / 100,
        "start_date": p.start_date.isoformat(), "end_date": p.end_date.isoformat(), "status": policy_status(p),
        "chain": {"state": p.chain_state, "tx": p.chain_tx, "at": stamp(p.chain_at)},
    }


def policies(db: Session, rows: list[Policy]) -> list[dict]:
    """A payment is shown only after the blockchain confirmed it. The limit for a new one also counts those on their way."""
    used = dict(db.execute(
        select(Claim.policy_id, func.sum(Decision.amount)).join(Decision, Decision.claim_id == Claim.id)
        .where(Claim.status == "approved", Claim.policy_id.in_([p.id for p in rows])).group_by(Claim.policy_id)).all()) if rows else {}
    return [policy(p, int(used.get(p.id) or 0)) for p in rows]


def file(f: ClaimFile, area: str) -> dict:
    base = f"/api/{area}/files/{f.id}"
    return {
        "id": str(f.id), "kind": f.kind, "image_type": f.image_type, "width": f.width, "height": f.height, "size": f.size,
        "taken_at": stamp(f.taken_at), "has_location": f.latitude is not None, "wrong_type": rules.wrong_type(f),
        "preview": base + "/preview", "thumb": base + "/thumb", "original": base + "/original",
    }


def scan(s: Scan, area: str) -> dict:
    out = {
        "id": str(s.id), "file_id": str(s.file_id), "state": s.state, "progress": round(s.progress, 3), "message": s.error,
        "outline": s.outline, "created_at": stamp(s.created_at), "finished_at": stamp(s.finished_at), "experimental": True,
    }
    if s.state == "done":
        r = s.result or {}
        quality = r.get("quality") or {}
        out |= {
            "flood_percent": None if s.flood_bps is None else s.flood_bps / 100,
            "range": quality.get("flood_percentage_range"), "notes": quality.get("flags", []),
            "photo": f"/api/{area}/scans/{s.id}/photo", "map": f"/api/{area}/scans/{s.id}/flood",
            "width": r.get("width"), "height": r.get("height"), "test_model": (r.get("model") or {}).get("test_model", False),
            "seconds": r.get("seconds"), "views": r.get("views"), "model_version": (r.get("model") or {}).get("version"),
        }
        ground = (r.get("ground_resolution") or {}).get("gsd_m")
        if ground:                                        # real areas only when the file says how big a pixel is
            out |= {"flood_area_hectares": round(r["flood_pixels"] * ground**2 / 10_000, 3),
                    "crop_area_hectares": round(r["crop_pixels"] * ground**2 / 10_000, 3)}
    return out


def farmer_status(c: Claim) -> str:
    """Farmers see three states. A decision counts only once the blockchain has confirmed it."""
    return "pending" if c.status == "processing" else c.status


def claim_row(c: Claim) -> dict:
    d = c.decision if c.status in ("approved", "rejected") else None
    return {
        "code": c.code, "status": farmer_status(c), "crop": c.crop, "crop_name": CROPS[c.crop], "cause": c.cause, "cause_name": CAUSES[c.cause],
        "plot_name": c.plot.name, "plot_code": c.plot.code, "policy_code": c.policy.code, "product_name": c.policy.product.name,
        "damage_at": stamp(c.damage_at), "submitted_at": stamp(c.submitted_at), "damage_percent": None if c.damage_bps is None else c.damage_bps / 100,
        "chain_state": c.chain_state, "amount": d.amount if d else None, "decided_at": stamp(d.chain_at) if d else None,
        "checking": any(s.state in ("queued", "running") for s in c.scans),
        "test_model": any(s.state == "done" and ((s.result or {}).get("model") or {}).get("test_model") for s in c.scans),
    }


def claim_detail(db: Session, c: Claim, area: str) -> dict:
    out = claim_row(c)
    scans = sorted(c.scans, key=lambda s: s.created_at, reverse=True)
    newer = db.scalar(select(Claim.code).where(Claim.previous_claim_id == c.id))
    out |= {
        "description": c.description, "account": "•••• " + c.account_number[-4:], "account_name": c.account_name,
        "policy": policies(db, [c.policy])[0], "plot": plot(c.plot),
        "files": [file(f, area) for f in c.files], "scans": [scan(s, area) for s in scans],
        "previous_code": c.previous.code if c.previous else None, "corrected_by": newer,
        "chain": {"state": c.chain_state, "tx": c.chain_tx, "at": stamp(c.chain_at)},
        "deciding": c.status == "processing",
    }
    d = c.decision
    if d and c.status in ("approved", "rejected"):
        out["decision"] = {"kind": d.kind, "at": stamp(d.chain_at), "tx": d.chain_tx}
        if d.kind == "approve":
            bank = db.scalar(select(BankTransaction).where(BankTransaction.claim_id == c.id))
            out["decision"] |= {"amount": d.amount, "transaction_number": d.transaction_number,
                                "to_name": bank.to_name if bank else c.account_name, "from": bank.from_account if bank else None}
        else:
            out["decision"] |= {"reason_type": d.reason_type, "reason": REASONS.get(d.reason_type, d.reason_type), "reason_text": d.reason_text}
    return out


def claim_for_officer(db: Session, c: Claim) -> dict:
    out = claim_detail(db, c, "officer")
    failed = db.scalar(select(ChainJob).where(ChainJob.claim_id == c.id, ChainJob.kind == "claim").order_by(ChainJob.id.desc()).limit(1)) \
        if c.chain_state == "failed" else rules.failed_evidence(db, c) if c.status == "pending" else None
    out |= {
        "status": c.status, "farmer": farmer(c.farmer, full_account=True), "checks": rules.current_checks(db, c),
        "not_recorded": failed.error if failed else None,
        "evidence_version": rules.evidence_version(c), "account_number": c.account_number, "bank_code": c.bank_code,
        "trigger": {
            "percent": c.policy.trigger_bps / 100,
            "reached": None if c.damage_bps is None else c.damage_bps >= c.policy.trigger_bps,
        },
        "cause_covered": c.cause in c.policy.product.causes,
        "remaining": rules.remaining(db, c.policy),
    }
    d = c.decision
    if d:
        out["decision_by"] = d.officer.name
        if c.status == "processing":
            out["waiting_decision"] = {"kind": d.kind, "amount": d.amount, "transaction_number": d.transaction_number, "at": stamp(d.created_at)}
    others = db.scalars(select(Claim).where(Claim.farmer_id == c.farmer_id, Claim.id != c.id).order_by(Claim.submitted_at.desc()).limit(5))
    out["other_claims"] = [claim_row(o) for o in others]
    return out
