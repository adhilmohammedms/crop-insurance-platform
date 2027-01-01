"""
Background work: python -m app.worker

  chain   writes claims and decisions to the blockchain, one at a time, and pays approved claims
  scans   runs the flood model on aerial images
  push    sends phone notifications
  tidy    removes uploads that never became part of a claim

Everything it does is driven by rows in the database, so it can be stopped at any moment and simply
continues after a restart.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import signal
import threading
import time
from pathlib import Path
from typing import Optional

import httpx
from sqlalchemy import and_, case, delete, exists, func, or_, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, aliased

from . import hashes
from .catalog import rupees
from .config import MANUAL_BPS, get_settings
from .db import engine, session_scope
from .models import (
    BankTransaction, ChainDeployment, ChainJob, Claim, ClaimFile, Decision, LoginAttempt, LoginSession, Notification, Policy, Scan, User,
)
from .security import now
from .services import files as file_store
from .services import push
from .services.chain import ChainDown, ChainMismatch, ChainRefused, Receipt, Sent, farmer_wallet, get_chain
from .services.claims import audit, evidence_changed, notify, policy_end, policy_start
from .services.evidence import Evidence, scan_files
from .services.verify import verify_claim

log = logging.getLogger("worker")
stopping = threading.Event()
HEARTBEAT = Path("/tmp/worker-alive")
CHAIN_LOCK = 26120001
CONFIRM_SECONDS = 12


# ================================================================ blockchain

def next_chain_job(db: Session) -> Optional[ChainJob]:
    """
    A job whose transaction was already signed comes first, always. Otherwise the oldest job that does
    not have to wait: the claim itself waits only for its policy, everything else of a claim waits for the
    claim itself (which can be younger, after "Record again") and for what was asked before.
    """
    earlier, policy_job = aliased(ChainJob), aliased(ChainJob)
    blocked = or_(
        and_(ChainJob.kind != "claim", exists().where(earlier.claim_id == ChainJob.claim_id, earlier.state == "waiting", earlier.id != ChainJob.id,
                                                      or_(earlier.kind == "claim", earlier.id < ChainJob.id))),
        exists().where(and_(policy_job.kind == "policy", policy_job.state == "waiting", Claim.id == ChainJob.claim_id,
                            policy_job.policy_id == Claim.policy_id)),
    )
    signed = db.scalar(select(ChainJob).where(ChainJob.state == "waiting", ChainJob.tx_hash.is_not(None)).order_by(ChainJob.id).limit(1))
    if signed:
        return signed if signed.next_try_at <= now() else None
    return db.scalar(select(ChainJob).where(ChainJob.state == "waiting", ChainJob.next_try_at <= now(), ~blocked)
                     .order_by(ChainJob.id).limit(1))


class Work:
    """What one job wants the chain to look like, how to get there, and what to do afterwards."""

    def __init__(self, db: Session, job: ChainJob):
        self.db, self.job, self.chain = db, job, get_chain()
        self.claim = db.get(Claim, job.claim_id) if job.claim_id else None
        self.policy = db.get(Policy, job.policy_id) if job.policy_id else (self.claim.policy if self.claim else None)
        self.decision = db.scalar(select(Decision).where(Decision.id == job.decision_id)) if job.decision_id else None
        self.role = "decider" if job.kind in ("approve", "reject") else "recorder"

    def damage(self) -> int:
        return MANUAL_BPS if self.claim.damage_bps is None else self.claim.damage_bps

    def call(self):
        c, functions = self.claim, self.chain.contract("ClaimManager").functions
        if self.job.kind == "policy":
            p = self.policy
            p.farmer.wallet = farmer_wallet(p.farmer.number)
            return self.chain.contract("PolicyRegistry").functions.registerPolicy(
                p.code, p.product_code, p.plot.code, p.farmer.wallet, p.sum_insured, p.trigger_bps,
                int(policy_start(p).timestamp()), int(policy_end(p).timestamp()))
        if self.job.kind == "claim":
            return functions.submitClaim((
                c.code, c.policy.code, c.plot.code, c.crop, c.cause, int(c.damage_at.timestamp()),
                int(c.damage_date.strftime("%Y%m%d")), self.damage(), c.photos_hash, c.account_hash, c.details_hash,
                c.previous.code if c.previous else ""))
        if self.job.kind == "evidence":
            return functions.updateEvidence(c.code, self.damage(), c.photos_hash, c.details_hash)
        d = self.decision
        if self.job.kind == "approve":
            return functions.approveClaim(c.code, d.amount, d.transaction_number, d.officer.login)
        return functions.rejectClaim(c.code, d.reason_type, d.reason_hash, d.officer.login)

    def already_done(self) -> Optional[Receipt]:
        """
        Is the result on the chain already? Then find the transaction that did it. A record that only has
        the same number, but says something else, is never taken for ours.
        """
        kind = self.job.kind
        if kind == "policy":
            p, record = self.policy, self.chain.read_policy(self.policy.code)
            if record is None:
                return None
            if (record["product"], record["field_id"], record["farmer"].lower(), record["sum_insured"], record["trigger_bps"], record["start"], record["end"]) != (
                    p.product_code, p.plot.code, farmer_wallet(p.farmer.number).lower(), p.sum_insured, p.trigger_bps,
                    int(policy_start(p).timestamp()), int(policy_end(p).timestamp())):
                raise ChainRefused("OtherRecord")
            p.farmer.wallet = farmer_wallet(p.farmer.number)
            return self._from_log("PolicyRegistry", "PolicyRegistered", p.code)
        c, record = self.claim, self.chain.read_claim(self.claim.code)
        if kind == "claim":
            if record is None:
                return None
            # the account fingerprint contains a random secret of this farmer, so no other claim can have the same one
            if (record["policy_id"], record["field_id"], record["crop"], record["cause"], record["damage_at"], record["account_hash"], record["previous_claim_id"]) != (
                    c.policy.code, c.plot.code, c.crop, c.cause, int(c.damage_at.timestamp()), c.account_hash, c.previous.code if c.previous else ""):
                raise ChainRefused("OtherRecord")
            return self._from_log("ClaimManager", "ClaimRecorded", c.code)
        if record is None:
            raise ChainDown("the claim itself is not on the chain yet")
        if kind == "evidence":
            if record["state"] != "pending":
                return Receipt(True, "", now())
            # Only new evidence may be added. If anything recorded was changed since, the change must not become official.
            evidence = Evidence(c, from_disk=True)
            match = evidence.match(record)
            own = c.details_hash in (evidence.details_hash(), evidence.details_hash(with_time=False))      # the second one: queued before an update
            if not match.known or match.damage_bps != record["damage_bps"] or not own or (evidence.photos_hash(), evidence.damage_bps) != (
                    c.photos_hash, c.damage_bps):
                raise ChainRefused("DataChanged")
            return Receipt(True, "", now()) if match.current else None
        d = self.decision
        if record["state"] == "pending":
            if kind == "approve" and verify_claim(self.db, c, self.chain)["state"] == "changed":
                raise ChainRefused("DataChanged")           # never pay for a claim somebody edited in the database
            return None
        if (record["state"], record["transaction_number"]) != ("approved", d.transaction_number) and (record["state"], record["reason_hash"]) != ("rejected", d.reason_hash):
            self._adopt(record)
        return self._from_log("ClaimManager", "ClaimApproved" if record["state"] == "approved" else "ClaimRejected", c.code)

    def _adopt(self, record: dict) -> None:
        """
        The chain holds a decision this database does not know, for example because an older backup was
        restored. The blockchain counts, so its decision replaces the new one. Nothing is paid twice.
        """
        db, d = self.db, self.decision
        asked_by, approved = d.officer_id, record["state"] == "approved"
        d.kind = "approve" if approved else "reject"
        d.amount, d.transaction_number = (record["amount"], record["transaction_number"]) if approved else (None, None)
        d.reason_type, d.reason_hash = (None, None) if approved else (record["reason_type"], record["reason_hash"])
        d.reason_text = None if approved else "The text of this reason is no longer in the database."
        d.officer_id = db.scalar(select(User.id).where(User.role == "officer", User.login == record["officer"])) or d.officer_id
        audit(db, None, "decision_restored", self.claim, kind=d.kind, amount=d.amount)
        notify(db, asked_by, "refused", f"Claim {self.claim.code} was already decided",
               f"The blockchain shows that this claim was {record['state']} earlier. That decision counts, yours was not recorded.", self.claim)
        db.flush()

    def _from_log(self, contract: str, event: str, code: str) -> Receipt:
        from eth_utils import keccak
        found = self.chain.find_event(contract, event, keccak(text=code))
        if found is None:
            raise ChainDown("the record exists but its transaction was not found yet")
        return found

    # ------------------------------------------------------------ afterwards

    def finish(self, receipt: Receipt) -> None:
        db, job = self.db, self.job
        if job.kind in ("approve", "reject") and self.decision.kind == "approve":      # after _adopt the two can differ
            self._account_unchanged()
        job.state, job.done_at, job.error = "done", now(), None
        job.tx_hash, job.raw_tx = receipt.tx_hash or job.tx_hash, None
        if job.kind == "policy":
            self.policy.chain_state, self.policy.chain_tx, self.policy.chain_at = "recorded", receipt.tx_hash, receipt.at
        elif job.kind == "claim":
            self.claim.chain_state, self.claim.chain_tx, self.claim.chain_at = "recorded", receipt.tx_hash, receipt.at
            audit(db, None, "claim_recorded", self.claim, tx=receipt.tx_hash)
        elif job.kind in ("approve", "reject"):
            self._decided(receipt)

    def _account_unchanged(self) -> None:
        """The bank entry must go to the account that was recorded with the claim. Otherwise it waits until that is repaired."""
        claim, job = self.claim, self.job
        if hashes.account_hash(claim.farmer.salt, claim.account_name, claim.account_number, claim.bank_code) == self.chain.read_claim(claim.code)["account_hash"]:
            return
        words = "the bank account of this claim was changed in the database after it was recorded. The bank payment waits until the recorded account is back"
        if job.error != words[:300]:
            notify(self.db, self.decision.officer_id, "refused", f"Claim {claim.code} needs your attention", f"The payment is not finished because {words}.", claim)
        job.tx_hash = job.raw_tx = None                 # its result is found on the chain next time, and other claims go on meanwhile
        self.db.commit()
        raise ChainDown(words)

    def _decided(self, receipt: Receipt) -> None:
        db, claim, d = self.db, self.claim, self.decision
        repeated = d.chain_tx is not None               # written again after the blockchain had lost it: the farmer knows already
        d.chain_tx, d.chain_at = receipt.tx_hash, receipt.at
        if d.kind == "approve":
            claim.status = "approved"
            bank = db.scalar(select(BankTransaction).where(BankTransaction.claim_id == claim.id)) or BankTransaction(claim_id=claim.id)
            bank.transaction_number, bank.from_account = d.transaction_number, "CropShield Insurance (demo)"
            bank.to_name, bank.to_account, bank.to_bank_code = claim.account_name, claim.account_number, claim.bank_code
            bank.amount, bank.at, bank.chain_tx = d.amount, receipt.at, receipt.tx_hash
            db.add(bank)
        else:
            claim.status = "rejected"
        audit(db, None, "decision_recorded", claim, tx=receipt.tx_hash, kind=d.kind)
        if repeated:
            return
        if d.kind == "approve":
            notify(db, claim.farmer_id, "approved", f"{rupees(d.amount)} paid for your claim",
                   f"Claim {claim.code} was approved. The money was sent to your account ending {claim.account_number[-4:]}.", claim)
        else:
            notify(db, claim.farmer_id, "rejected", "Your claim was not approved",
                   f"Claim {claim.code} was rejected. Open it to see the reason and correct the form.", claim)

    REFUSALS = {
        "DataChanged": "the stored data of this claim no longer matches the blockchain. Press Verify to see what was changed",
        "OtherRecord": "the blockchain already holds a different record with this number",
        "UnknownPolicy": "the policy is not on the blockchain",
        "InsurerBalanceTooLow": "the insurer's account does not have enough money",
        "AboveRemainingCoverage": "the amount is above the remaining coverage",
        "AlreadyDecided": "the claim is already decided on the blockchain",
    }

    def refused(self, reason: str) -> None:
        """The contract said no. A decision is taken back so the officer can decide again."""
        db, job = self.db, self.job
        job.state, job.error, job.done_at, job.raw_tx = "failed", reason[:300], now(), None
        log.error("job %s (%s) refused: %s", job.id, job.kind, reason)
        words = self.REFUSALS.get(reason, reason)
        if job.kind == "policy":
            self.policy.chain_state = "failed"
        elif job.kind in ("claim", "evidence"):
            audit(db, None, f"{job.kind}_refused", self.claim, reason=reason)
            if job.kind == "claim":
                self.claim.chain_state = "failed"
                self._take_back("the claim itself could not be recorded")
            what = "The claim" if job.kind == "claim" else "New evidence"
            for officer_id in db.scalars(select(User.id).where(User.role == "officer", User.active)).all():
                notify(db, officer_id, "refused", f"Claim {self.claim.code} needs your attention", f"{what} was not recorded on the blockchain because {words}.", self.claim)
        elif job.kind in ("approve", "reject"):
            self._take_back(words)

    def _take_back(self, words: str) -> None:
        """Undo a decision that was not recorded, so the claim can be decided again."""
        db, d = self.db, self.claim.decision
        if d is None or self.claim.status != "processing":
            return
        for other in db.scalars(select(ChainJob).where(ChainJob.decision_id == d.id, ChainJob.state == "waiting")):
            other.state, other.error, other.done_at = "failed", words[:300], now()
        audit(db, None, "decision_refused", self.claim, reason=words, kind=d.kind, amount=d.amount)
        notify(db, d.officer_id, "refused", f"Claim {self.claim.code} needs your attention",
               f"The decision was not recorded because {words}. Nothing was paid. Please decide again.", self.claim)
        db.delete(d)
        self.claim.status = "pending"


def run_chain_job(db: Session, job: ChainJob) -> None:
    work = Work(db, job)
    chain = work.chain
    job.attempts += 1

    # 1. a transaction from before a crash or a time-out
    if job.tx_hash:
        receipt = chain.receipt(job.tx_hash)
        if receipt is None and not chain.broadcast(Sent(job.tx_hash, job.raw_tx)):
            receipt = chain.receipt(job.tx_hash)
            if receipt is None:                     # it can never be included: start again from what the chain says
                job.tx_hash = job.raw_tx = None
                db.commit()
    # 2. nothing sent yet: is there anything to do, and would the contract accept it?
    if not job.tx_hash:
        try:
            done = work.already_done()
            if done:
                work.finish(done)
                db.commit()
                return
            call = work.call()
            chain.check(work.role, call)
        except ChainRefused as exc:
            if exc.name == "FutureDamageDate":      # the chain's clock moves with its blocks and is a few seconds behind
                raise ChainDown("waiting for the next block") from exc
            work.refused(exc.name)
            db.commit()
            return
        sent = chain.sign(work.role, call=call)
        job.tx_hash, job.raw_tx = sent.tx_hash, sent.raw
        db.commit()                                 # saved before it is sent
        chain.broadcast(sent)
        receipt = None

    # 3. wait until the chain confirms it
    deadline = time.monotonic() + CONFIRM_SECONDS
    while receipt is None:
        receipt = chain.receipt(job.tx_hash)
        if receipt is None:
            if time.monotonic() > deadline or stopping.is_set():
                raise ChainDown("the transaction is not confirmed yet")
            time.sleep(0.2)
    if receipt.ok:
        work.finish(receipt)
    else:
        try:
            chain.check(work.role, work.call())
            reason = "reverted"
        except ChainRefused as exc:
            reason = exc.name
        job.tx_hash = None
        work.refused(reason)
    db.commit()


def do_chain_job(db: Session, job: ChainJob) -> bool:
    """True if the job is finished. A job that fails waits longer each time and never stops the others for good."""
    job_id = job.id
    try:
        run_chain_job(db, job)
        return True
    except (ChainMismatch, OperationalError):
        raise
    except Exception as exc:  # noqa: BLE001
        expected = isinstance(exc, ChainDown)
        db.rollback()
        job = db.get(ChainJob, job_id)
        job.attempts += 1
        job.error = (str(exc) if expected else f"{type(exc).__name__}: {exc}")[:300]
        job.next_try_at = now() + dt.timedelta(seconds=min(15, 1 + job.attempts) if expected else min(60, 2 ** min(job.attempts, 6)))
        db.commit()
        if expected:
            log.warning("chain job %s waits: %s", job_id, exc)
        else:
            log.exception("chain job %s (%s) had an unexpected problem", job_id, job.kind)
        return False


def note_mismatch(problem: str) -> None:
    """Shown to the officers. Taken away again by the first check that succeeds."""
    with session_scope() as db:
        row = db.get(ChainDeployment, 1) or ChainDeployment(id=1, genesis_hash="", chain_id=0, addresses={}, ready=False)
        if row.problem != problem:
            log.error("STOPPED writing to the blockchain. %s", problem)
        row.problem = problem
        db.add(row)


CHECK_SECONDS = 20


def chain_loop() -> None:
    s, chain = get_settings(), get_chain()
    with engine().connect() as guard:
        try:
            # only one worker may write to the chain, even if two are started by mistake
            while not guard.scalar(select(func.pg_try_advisory_lock(CHAIN_LOCK))):
                guard.rollback()
                if stopping.wait(2):
                    return
            guard.commit()
            checked = None
            while not stopping.is_set():
                guard.execute(text("select 1"))      # fails if the lock's connection is lost, and the loop restarts
                guard.commit()
                pause = s.chain_poll_seconds
                try:
                    with session_scope() as db:
                        job = next_chain_job(db)
                        if job or checked is None or time.monotonic() - checked > CHECK_SECONDS:
                            chain.deploy(db)         # creates the contracts, or makes sure this is still our chain
                            if checked is None:
                                log.info("contracts are ready: %s", chain.addresses)
                            checked = time.monotonic()
                        if job and do_chain_job(db, job):
                            pause = 0
                except ChainMismatch as exc:
                    note_mismatch(str(exc))
                    checked, pause = None, 10
                except (ChainDown, ChainRefused) as exc:
                    log.warning("blockchain not available: %s", exc)
                    checked, pause = None, 3
                beat("chain")
                if pause:
                    stopping.wait(pause)
        finally:
            guard.invalidate()                       # really close it: a pooled connection would keep the lock


# ================================================================ flood scans

LEASE = dt.timedelta(minutes=2)
MAX_TRIES = 30
MODEL_DOWN = "The flood model cannot be reached right now. Trying again."
GAVE_UP = "The flood model could not be reached for a long time. The insurance officer can start the check again."


def take_scan(db: Session) -> Optional[Scan]:
    scan = db.scalar(
        select(Scan).where(or_(and_(Scan.state == "queued", Scan.next_try_at <= now()),
                               and_(Scan.state == "running", Scan.lease_until < now())))
        .order_by(case((Scan.claim_id.is_not(None), 0), else_=1), Scan.created_at).limit(1).with_for_update(skip_locked=True))
    if scan:
        scan.state, scan.lease_until, scan.progress = "running", now() + LEASE, 0.0
        scan.attempts += 1
        db.commit()
    return scan


def finish_scan(scan_id, *, result: Optional[dict] = None, error: Optional[str] = None, retry_in: Optional[int] = None,
                free_retry: bool = False) -> None:
    with session_scope() as db:
        scan = db.scalar(select(Scan).where(Scan.id == scan_id).with_for_update())
        if scan is None or scan.state != "running":
            if scan is None:                         # the picture was removed in the meantime
                file_store.remove_scan_folder(scan_id)
            return                                   # or the officer stopped it
        scan.lease_until = None
        if free_retry:
            scan.attempts -= 1
        if retry_in is not None and scan.attempts < MAX_TRIES:
            scan.state, scan.error, scan.next_try_at = "queued", error, now() + dt.timedelta(seconds=retry_in)
            return
        scan.finished_at = now()
        if result is None:
            scan.state, scan.error = "failed", (GAVE_UP if error == MODEL_DOWN else error or "The flood check failed.")[:300]
            return
        percentage = result.get("flood_percentage")
        scan.state, scan.progress, scan.error, scan.result = "done", 1.0, None, result
        scan.flood_bps = None if percentage is None else round(percentage * 100)
        if scan.claim_id:
            claim = db.scalar(select(Claim).where(Claim.id == scan.claim_id).with_for_update())
            evidence_changed(db, claim)
            asked_by = db.get(User, scan.requested_by)
            if asked_by.role == "officer":
                notify(db, claim.farmer_id, "scan", "New flood check on your claim",
                       f"The insurance officer added a flood check to claim {claim.code}.", claim)


def run_scan(scan: Scan) -> None:
    with session_scope() as db:
        file = db.get(ClaimFile, scan.file_id)
        body = {"image": file.path, "out_dir": file_store.scan_dir(scan.id), "image_type": file.image_type, "outline": scan.outline, "gsd_m": scan.gsd_m}
    result = error = None
    last = time.monotonic()
    try:
        with httpx.stream("POST", get_settings().model_url + "/scan", json=body, timeout=httpx.Timeout(10, read=60)) as response:
            if response.status_code == 409:
                return finish_scan(scan.id, error="Waiting for another check to finish.", retry_in=3, free_retry=True)
            if response.status_code == 424:
                return finish_scan(scan.id, error="The flood model is not installed on this server, so this claim needs a manual assessment.")
            if response.status_code >= 400:
                return finish_scan(scan.id, error=f"The flood model refused the image ({response.status_code}).")
            for line in response.iter_lines():
                event = json.loads(line) if line else {}
                if "result" in event:
                    result = event["result"]
                elif "error" in event:
                    error = event["error"]
                elif time.monotonic() - last > 0.7:
                    last = time.monotonic()
                    with session_scope() as db:
                        row = db.scalar(select(Scan).where(Scan.id == scan.id).with_for_update())
                        if row is None or row.state != "running":
                            return None              # stopped: closing the stream stops the model too
                        row.lease_until = now() + LEASE
                        row.progress = event.get("progress", row.progress)
                beat("scans")
                if stopping.is_set():
                    return finish_scan(scan.id, error=None, retry_in=0, free_retry=True)
    except (httpx.HTTPError, json.JSONDecodeError) as exc:
        log.warning("model service: %s", exc)
        return finish_scan(scan.id, error=MODEL_DOWN, retry_in=min(30, 3 * scan.attempts))
    if result is None:
        log.error("scan %s failed: %s", scan.id, error)
        return finish_scan(scan.id, error="The flood check could not read this image." if error else MODEL_DOWN,
                           retry_in=None if error else 5)
    made = scan_files(scan)
    result["mask_sha256"], result["shown_sha256"] = hashes.sha256_file(*made["map"]), hashes.sha256_file(*made["shown"])
    return finish_scan(scan.id, result=result)


def scan_loop() -> None:
    while not stopping.is_set():
        with session_scope() as db:
            scan = take_scan(db)
        if scan:
            run_scan(scan)
        beat("scans")
        if not scan:
            stopping.wait(0.5)


# ================================================================ notifications and tidying

def push_loop() -> None:
    while not stopping.is_set():
        with session_scope() as db:
            waiting = db.scalars(
                select(Notification).where(Notification.push_state == "waiting", Notification.created_at > now() - dt.timedelta(days=1))
                .order_by(Notification.push_attempts, Notification.created_at).limit(20)).all()
            for note in waiting:
                push.deliver(db, note)
                db.commit()
        beat("push")
        stopping.wait(1 if not any(n.push_state == "waiting" for n in waiting) else 10)


def tidy() -> None:
    old = now() - dt.timedelta(hours=get_settings().draft_file_hours)
    with session_scope() as db:
        for file_id in db.scalars(select(ClaimFile.id).where(ClaimFile.claim_id.is_(None), ClaimFile.created_at < old).limit(200)).all():
            # locked and looked at again: the farmer may be sending the claim at this very moment
            file = db.scalar(select(ClaimFile).where(ClaimFile.id == file_id, ClaimFile.claim_id.is_(None)).with_for_update(skip_locked=True))
            if file:
                file_store.delete_file(db, file)
            db.commit()
        db.execute(delete(LoginSession).where(LoginSession.expires_at < now()))
        db.execute(delete(LoginAttempt).where(or_(LoginAttempt.at < now() - dt.timedelta(days=60),
                                                  and_(LoginAttempt.ok.is_(False), LoginAttempt.at < now() - dt.timedelta(days=2)))))


def tidy_loop() -> None:
    while not stopping.is_set():
        tidy()
        stopping.wait(900)


# ================================================================ running

_beats: dict[str, float] = {}


def beat(name: str) -> None:
    _beats[name] = time.monotonic()
    if len(_beats) >= 3 and all(time.monotonic() - t < 90 for t in _beats.values()):
        try:
            HEARTBEAT.touch()
        except OSError:
            pass


def forever(name: str, loop) -> None:
    """A loop must never die for good: log the problem, wait a moment, start it again."""
    while not stopping.is_set():
        try:
            loop()
        except OperationalError:
            log.warning("%s: the database is not available", name)
            stopping.wait(2)
        except Exception:  # noqa: BLE001
            log.exception("%s stopped unexpectedly, starting it again", name)
            stopping.wait(3)


def start() -> list[threading.Thread]:
    stopping.clear()
    threads = [threading.Thread(target=forever, args=(n, f), name=n, daemon=True)
               for n, f in (("chain", chain_loop), ("scans", scan_loop), ("push", push_loop), ("tidy", tidy_loop))]
    for thread in threads:
        thread.start()
    return threads


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    signal.signal(signal.SIGTERM, lambda *_: stopping.set())
    signal.signal(signal.SIGINT, lambda *_: stopping.set())
    threads = start()
    log.info("worker started")
    while not stopping.wait(1):
        pass
    for thread in threads:
        thread.join(timeout=15)


if __name__ == "__main__":
    main()
