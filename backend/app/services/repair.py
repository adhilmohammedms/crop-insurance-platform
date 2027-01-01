"""
Writes records again that the blockchain has lost, for example in a power cut: the database is safe on the
disk a moment earlier than the chain. This is never done by itself, because it trusts the database. The
administrator starts it: python -m app.cli repair-chain
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import ChainJob, Claim, Policy
from ..security import now
from .chain import LOST_RECORDS, Chain, ChainMismatch
from .claims import audit

WORDS = {"policy": "policy", "claim": "claim", "evidence": "evidence of claim", "approve": "payment of claim", "reject": "rejection of claim"}


def write_lost_records_again(db: Session, chain: Chain) -> list[str]:
    """The old jobs go back into the queue with their old numbers, so everything happens in the same order as before."""
    lost: list[ChainJob] = sorted(chain.lost_jobs(db), key=lambda job: job.id)
    names = []
    for job in lost:
        claim = db.get(Claim, job.claim_id, with_for_update=True) if job.claim_id else None
        names.append(f"{WORDS[job.kind]} {claim.code if claim else db.get(Policy, job.policy_id).code}")
        if job.kind == "policy":
            db.get(Policy, job.policy_id).chain_state = "waiting"
        elif job.kind == "claim":
            claim.chain_state = "waiting"
        elif job.kind in ("approve", "reject"):
            if claim.decision is None or claim.decision.id != job.decision_id:
                names.pop()
                job.tx_hash = None
                continue
            claim.status, job.kind = "processing", claim.decision.kind
        job.state, job.tx_hash, job.raw_tx, job.done_at = "waiting", None, None, None
        job.attempts, job.next_try_at, job.error = 0, now(), "written again after the blockchain had lost it"
        audit(db, None, "record_lost", claim, kind=job.kind)
    return names


def same_chain(db: Session, chain: Chain, row) -> bool:
    """Is it our chain, only shorter? Records can be written again to it, but not to a different one."""
    try:
        chain.check_same(db, row)
    except ChainMismatch as exc:
        return str(exc) == LOST_RECORDS
    return True
