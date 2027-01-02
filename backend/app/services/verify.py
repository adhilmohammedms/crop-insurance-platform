"""The Verify button: does the database still say what was written on the blockchain?"""

from __future__ import annotations

import datetime as dt
import time
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import hashes
from ..catalog import CAUSES, CROPS, PRODUCTS, REASONS, rupees
from ..config import IST
from ..models import BankTransaction, ChainJob, Claim
from .chain import Chain
from .claims import policy_end, policy_start
from .evidence import Evidence

LOOK_AGAIN = 0.25           # seconds
PRODUCT_NAMES = {p["code"]: p["name"] for p in PRODUCTS}


def _moment(value: Optional[int]) -> str:
    return dt.datetime.fromtimestamp(value, IST).strftime("%d %b %Y, %I:%M %p") if value else "–"


def _short(value: Optional[str]) -> str:
    return "none" if not value else value[:10] + "…" + value[-6:] if len(value) > 20 else value


def _unix(moment: Optional[dt.datetime]) -> Optional[int]:
    return int(moment.timestamp()) if moment else None


def _rupees(value: Optional[int]) -> str:
    return "none" if value is None else rupees(value)


def _percent(value: Optional[int]) -> str:
    return "Manual assessment" if value is None else f"{value / 100:.2f}%"


def estimate(value: int) -> str:
    """The flood share as the pages show it, see estimate() in frontend/src/shared/format.ts."""
    start = min(95, value // 500 * 5)
    return f"{start}–{start + 5}%" if value else "0%"


def _named(names: dict[str, str]):
    return lambda code: names.get(code, str(code))


def answer(state: str, message: str, rows: Optional[list] = None) -> dict[str, Any]:
    rows = rows or []
    return {"state": state, "message": message, "rows": rows, "changed": [r["label"] for r in rows if not r["same"]],
            "checked_at": dt.datetime.now(IST).isoformat(timespec="seconds")}


def verify_claim(db: Session, claim: Claim, chain: Chain, for_farmer: bool = False) -> dict[str, Any]:
    """
    The worker may finish something between two of the questions below, and then old and new values would
    be compared. So a difference counts only if it is still the same when everything is read once more.
    """
    found = compare(db, claim, chain, for_farmer)
    for _ in range(4):
        if found["state"] != "changed":
            break
        time.sleep(LOOK_AGAIN)
        db.flush()
        db.expire_all()
        before, found = found, compare(db, claim, chain, for_farmer)
        if (found["state"], found["message"], found["rows"]) == (before["state"], before["message"], before["rows"]):
            break
    return found


def compare(db: Session, claim: Claim, chain: Chain, for_farmer: bool) -> dict[str, Any]:
    """
    The blockchain is always asked, whatever the database says about the state of the claim. Every
    fingerprint is worked out again, from the rows as they are now and from the bytes of the stored
    pictures. "Waiting" is only accepted if there really is open work for this claim.
    """
    open_jobs = set(db.scalars(select(ChainJob.kind).where(ChainJob.claim_id == claim.id, ChainJob.state == "waiting")))
    record = chain.read_claim(claim.code)
    policy = chain.read_policy(claim.policy.code)

    if record is None:
        if claim.chain_state == "waiting" and "claim" in open_jobs:
            return answer("waiting", "This claim is not on the blockchain yet.")
        if claim.chain_state == "failed":
            return answer("waiting", "The blockchain did not accept this claim, so there is nothing to compare yet.")
        return answer("changed", "The database says this claim was recorded, but the blockchain has no record of it.")
    if policy is None:
        return answer("changed", "The blockchain has no record of the policy of this claim.")
    if claim.chain_state != "recorded" and "claim" in open_jobs:
        return answer("waiting", "This claim is being recorded right now. Please try again in a moment.")

    rows: list[dict[str, Any]] = []

    def row(label: str, database: Any, on_chain: Any, show=str) -> None:
        rows.append({"label": label, "database": show(database), "blockchain": show(on_chain), "same": database == on_chain})

    def transaction(label: str, tx: Optional[str], contract: str, event: str) -> None:
        good = chain.transaction_did(tx, contract, event, claim.code)
        rows.append({"label": label, "database": _short(tx), "blockchain": _short(tx) if good else "another transaction", "same": good})

    # ---- the claim itself
    if claim.chain_state != "recorded":
        row("Recorded on the blockchain", "no", "yes")
    row("Claim ID", claim.code, record["claim_id"])
    row("Policy ID", claim.policy.code, record["policy_id"])
    row("Field ID", claim.plot.code, record["field_id"])
    row("Crop", claim.crop, record["crop"], _named(CROPS))
    row("Cause", claim.cause, record["cause"], _named(CAUSES))
    row("Date of damage", _unix(claim.damage_at), record["damage_at"], _moment)
    row("Day of damage", claim.damage_date.strftime("%Y%m%d"), str(record["damage_day"]))
    row("Earlier claim", claim.previous.code if claim.previous else "", record["previous_claim_id"], lambda v: v or "none")
    row("Bank account", hashes.account_hash(claim.farmer.salt, claim.account_name, claim.account_number, claim.bank_code), record["account_hash"], _short)

    # ---- the evidence. While new evidence is on its way, the blockchain still holds the version before it.
    evidence = Evidence(claim, from_disk=True)
    match = evidence.match(record)
    on_its_way = "evidence" in open_jobs
    fine = lambda version: version == 0 or (version is not None and on_its_way)  # noqa: E731
    pictures = f"Photos and images ({len(evidence.files)})" + (f", {evidence.missing} missing" if evidence.missing else "")
    for label, version, now_, then in (
        (pictures, match.photos, evidence.photos_hash(), record["photos_hash"]),
        ("Description, time of sending and flood map", match.details, evidence.details_hash(), record["details_hash"]),
    ):
        rows.append({"label": label, "database": _short(now_), "blockchain": _short(then) + (" (new evidence is being added)" if version else ""),
                     "same": fine(version)})
    on_chain = evidence.damage_bps if on_its_way and match.known and record["damage_bps"] == match.damage_bps else record["damage_bps"]
    # The exact numbers are compared. They are shown only if they differ, because both can lie in the same range.
    row("Damage", claim.damage_bps, on_chain, _percent if claim.damage_bps is None or claim.damage_bps != on_chain else estimate)
    if claim.chain_state == "recorded":
        transaction("Transaction of the claim", claim.chain_tx, "ClaimManager", "ClaimRecorded")
        row("Recorded on", _unix(claim.chain_at), record["submitted_at"], _moment)

    # ---- the decision and the payment
    d, state = claim.decision, record["state"]
    being_decided = claim.status == "processing" and bool({"approve", "reject"} & open_jobs)
    if not being_decided:
        row("Status", claim.status, state, str.capitalize)
    elif state == "pending":
        row("Status", "pending", state, str.capitalize)
    if state != "pending":
        row("Decided by", d.officer.login if d else "none", record["officer"])
        if for_farmer:                                    # the officer's login name is not the farmer's business
            rows[-1] |= {"database": "Insurance officer" if rows[-1]["same"] else "someone else", "blockchain": "Insurance officer"}
    if state == "approved":
        row("Approved amount", d.amount if d else None, record["amount"], _rupees)
        row("Test rupees paid", chain.paid_for_claim(claim.code), record["amount"], _rupees)
        row("Transaction number", d.transaction_number if d else "none", record["transaction_number"])
        if not being_decided:
            bank = db.scalar(select(BankTransaction).where(BankTransaction.claim_id == claim.id))
            row("Bank: amount", bank.amount if bank else None, record["amount"], _rupees)
            row("Bank: transaction number", bank.transaction_number if bank else "none", record["transaction_number"])
            row("Bank: date", _unix(bank.at) if bank else None, record["decided_at"], _moment)
            row("Bank: paid to account", hashes.account_hash(claim.farmer.salt, bank.to_name, bank.to_account, bank.to_bank_code) if bank else "none",
                record["account_hash"], _short)
            transaction("Transaction of the payment", d.chain_tx if d and bank and d.chain_tx == bank.chain_tx else None, "ClaimManager", "ClaimApproved")
    elif state == "rejected":
        row("Reason", d.reason_type if d else None, record["reason_type"], _named(REASONS))
        row("Full text of the reason", hashes.reason_hash(claim.farmer.salt, claim.code, d.reason_text) if d and d.reason_text else "none", record["reason_hash"], _short)
        if not being_decided:
            transaction("Transaction of the decision", d.chain_tx if d else None, "ClaimManager", "ClaimRejected")
    if state != "pending" and not being_decided:
        row("Date of the decision", _unix(d.chain_at) if d else None, record["decided_at"], _moment)

    # ---- the policy
    p = claim.policy
    row("Policy: type", p.product_code, policy["product"], _named(PRODUCT_NAMES))
    row("Policy: field", p.plot.code, policy["field_id"])
    row("Policy: amount covered", p.sum_insured, policy["sum_insured"], _rupees)
    row("Policy: pays from", p.trigger_bps, policy["trigger_bps"], _percent)
    row("Policy: first day", _unix(policy_start(p)), policy["start"], _moment)
    row("Policy: last day", _unix(policy_end(p)), policy["end"], _moment)
    row("Policy: farmer's test-rupee account", (claim.farmer.wallet or "").lower(), policy["farmer"].lower(), _short)

    changed = sum(not r["same"] for r in rows)
    if changed:
        return answer("changed", f"{changed} of {len(rows)} values {'does' if changed == 1 else 'do'} not match the blockchain.", rows)
    return answer("matches", f"All {len(rows)} values are exactly as recorded.", rows)
