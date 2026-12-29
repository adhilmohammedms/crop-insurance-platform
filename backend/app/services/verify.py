"""The Verify button: does the database still say what was written on the blockchain?"""

from __future__ import annotations

import datetime as dt
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import hashes
from ..catalog import CAUSES, CROPS, REASONS, rupees
from ..config import IST
from ..models import BankTransaction, Claim
from . import files as file_store
from .chain import Chain
from .claims import iso, latest_scan, policy_end, policy_start, scan_summary


def _moment(value: Optional[int]) -> str:
    return dt.datetime.fromtimestamp(value, IST).strftime("%d %b %Y, %I:%M %p") if value else "–"


def _short(value: str) -> str:
    return value[:10] + "…" + value[-6:] if len(value) > 20 else value


def verify_claim(db: Session, claim: Claim, chain: Chain) -> dict[str, Any]:
    """
    Every value is recalculated now: fingerprints from the texts in the database and from the bytes of
    the stored photos. So a changed row, a swapped photo or an edited amount all show up.
    """
    if claim.chain_state != "recorded":
        return {"state": "waiting", "rows": [], "message": "This claim is not on the blockchain yet."}
    record = chain.read_claim(claim.code)
    policy = chain.read_policy(claim.policy.code)
    rows: list[dict[str, Any]] = []

    def row(label: str, database: Any, on_chain: Any, show=str) -> None:
        rows.append({"label": label, "database": show(database), "blockchain": show(on_chain), "same": database == on_chain})

    if record is None or policy is None:
        return {"state": "changed", "rows": [], "message": "The blockchain has no record of this claim or its policy."}

    salt = claim.farmer.salt
    row("Claim ID", claim.code, record["claim_id"])
    row("Policy ID", claim.policy.code, record["policy_id"])
    row("Field ID", claim.plot.code, record["field_id"])
    row("Crop", claim.crop, record["crop"], lambda v: CROPS.get(v, v))
    row("Cause", claim.cause, record["cause"], lambda v: CAUSES.get(v, v))
    row("Date of damage", int(claim.damage_at.timestamp()), record["damage_at"], _moment)
    row("Day of damage", claim.damage_date.strftime("%Y%m%d"), str(record["damage_day"]))
    row("Damage", claim.damage_bps, record["damage_bps"], lambda v: "Manual assessment" if v is None else f"{v / 100:.2f}%")

    fingerprints, missing = [], 0
    for file in claim.files:
        path = file_store.absolute(file.path)
        if path.is_file():
            fingerprints.append((file.kind, hashes.sha256_file(path)))
        else:
            missing += 1
            fingerprints.append((file.kind, "missing"))
    row(f"Photos ({len(claim.files)})" + (f", {missing} missing" if missing else ""), hashes.photos_hash(fingerprints), record["photos_hash"], _short)
    row("Bank account", hashes.account_hash(salt, claim.account_name, claim.account_number, claim.bank_code), record["account_hash"], _short)
    scan = latest_scan(claim) if claim.cause == "flood" else None
    summary = scan_summary(scan)
    if scan and summary:
        mask = file_store.absolute(file_store.scan_dir(scan.source_id or scan.id) + "/mask.png")
        summary["map"] = hashes.sha256_file(mask) if mask.is_file() else "missing"
    row("Description and flood map", hashes.details_hash(salt, claim.description, iso(claim.damage_at), summary), record["details_hash"], _short)
    row("Earlier claim", claim.previous.code if claim.previous else "", record["previous_claim_id"], lambda v: v or "None")
    decided = claim.status if claim.status in ("approved", "rejected") else "pending"
    if not (claim.status == "processing" and record["state"] != "pending"):      # just being recorded
        row("Status", decided, record["state"], str.capitalize)

    d = claim.decision
    if record["state"] == "approved" and claim.status != "processing":
        bank = db.scalar(select(BankTransaction).where(BankTransaction.claim_id == claim.id))
        row("Approved amount", d.amount if d else None, record["amount"], lambda v: rupees(v) if v is not None else "None")
        row("Bank transaction amount", bank.amount if bank else None, record["amount"], lambda v: rupees(v) if v is not None else "None")
        row("Test rupees paid", chain.paid_for_claim(claim.code), record["amount"], rupees)
        row("Transaction number", d.transaction_number if d else "None", record["transaction_number"])
        row("Paid to account", hashes.account_hash(salt, bank.to_name, bank.to_account, bank.to_bank_code) if bank else "None", record["account_hash"], _short)
        row("Transaction date", int(d.chain_at.timestamp()) if d and d.chain_at else None, record["decided_at"], _moment)
        row("Decided by", d.officer.login if d else "None", record["officer"])
    elif record["state"] == "rejected" and claim.status != "processing":
        row("Reason type", d.reason_type if d else None, record["reason_type"], lambda v: REASONS.get(v, str(v)))
        row("Full reason text", hashes.reason_hash(salt, claim.code, d.reason_text) if d and d.reason_text else "None", record["reason_hash"], _short)
        row("Date of decision", int(d.chain_at.timestamp()) if d and d.chain_at else None, record["decided_at"], _moment)
        row("Decided by", d.officer.login if d else "None", record["officer"])

    row("Policy: amount covered", claim.policy.sum_insured, policy["sum_insured"], rupees)
    row("Policy: first day", int(policy_start(claim.policy).timestamp()), policy["start"], _moment)
    row("Policy: last day", int(policy_end(claim.policy).timestamp()), policy["end"], _moment)
    row("Policy: farmer's test-rupee account", claim.farmer.wallet.lower(), policy["farmer"].lower(), _short)

    changed = [r["label"] for r in rows if not r["same"]]
    return {
        "state": "changed" if changed else "matches", "rows": rows, "changed": changed,
        "message": f"{len(changed)} of {len(rows)} values were changed after they were recorded." if changed
        else f"All {len(rows)} values are exactly as recorded.",
        "checked_at": dt.datetime.now(IST).isoformat(timespec="seconds"),
    }
