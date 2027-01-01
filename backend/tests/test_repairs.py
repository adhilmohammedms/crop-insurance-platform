"""Rare situations in which something went wrong before: found by the reviewers, each with the way out."""
import pytest
from app import worker
from app.db import session_scope
from app.models import BankTransaction, ChainDeployment, Notification
from app.services.chain import LOST_RECORDS, ChainMismatch, get_chain
from app.services.evidence import Evidence
from app.services.repair import same_chain, write_lost_records_again
from conftest import Farmer, aerial, claim_row, days_back, edit, error, job_for, recorded, run_scans, settle, wallet
from sqlalchemy import func, select

RUPEE = 100


def refuse_the_claim(monkeypatch, code):
    """The contract says no to this claim, as if its policy was unknown."""
    real = worker.Work.call
    monkeypatch.setattr(worker.Work, "call", lambda self: get_chain().contract("ClaimManager").functions.submitClaim(
        (code, "PLC-NOWHERE", "F", "c", "c", 1, 1, 1, b"1" * 32, b"1" * 32, b"1" * 32, "")) if self.job.kind == "claim" else real(self))


def test_record_again_works_when_evidence_is_waiting_too(farmer, officer, db, monkeypatch):
    image = farmer.upload(aerial(0.3), "aerial", image_type="colour")
    code = farmer.claim(files=[farmer.upload()["id"], image["id"]])["code"]
    run_scans()                                                          # done before the claim is recorded
    with monkeypatch.context() as m:
        refuse_the_claim(m, code)
        with session_scope() as s:
            while (job := worker.next_chain_job(s)) and job.kind != "evidence":
                worker.run_chain_job(s, job)
    assert officer.get(f"/claims/{code}")["not_recorded"] == "UnknownPolicy"
    officer.post(f"/claims/{code}/aerial", 201, files={"file": ("a.png", aerial(0.6))}, data={"image_type": "colour"})
    run_scans()
    officer.post(f"/claims/{code}/record")
    officer.post(f"/claims/{code}/reject", json={"reason_type": "other", "reason_text": "Decided right after that"})
    settle()
    assert claim_row(db, code).status == "rejected" and officer.get(f"/claims/{code}/verify")["state"] == "matches"


def test_records_lost_by_the_chain_are_noticed_and_written_again(farmer, officer, db):
    """After a power cut the chain can miss its newest blocks, while the database still has everything."""
    chain = get_chain()
    rpc = chain.w3.provider.make_request
    old = recorded(farmer, damage_at=days_back(12))                      # stays on the chain, its decision is lost
    point = rpc("evm_snapshot", [])["result"]
    officer.post(f"/claims/{old}/reject", json={"reason_type": "other", "reason_text": "The first decision"})
    other = Farmer()
    paid, waiting = recorded(other), recorded(farmer)
    officer.post(f"/claims/{paid}/approve", json={"amount": 700 * RUPEE})
    officer.post(f"/claims/{waiting}/aerial", 201, files={"file": ("a.png", aerial(0.6))}, data={"image_type": "colour"})
    run_scans()
    settle()
    numbers = (claim_row(db, paid).decision.transaction_number, claim_row(db, old).decision.transaction_number)
    told = db.scalar(select(func.count()).select_from(Notification))
    assert rpc("evm_revert", [point])["result"] and chain.claim_state(paid) == "none"

    with pytest.raises(ChainMismatch) as problem, session_scope() as s:
        chain.deploy(s)                                                  # the check before anything new is written
    assert str(problem.value) == LOST_RECORDS
    worker.note_mismatch(LOST_RECORDS)
    assert officer.get("/system")["chain"]["state"] == "mismatch"
    assert error(farmer.get(f"/claims/{waiting}/verify", 503))["code"] == "chain_mismatch"
    officer.post(f"/claims/{waiting}/reject", json={"reason_type": "other", "reason_text": "Decided while it was stopped"})

    with session_scope() as s:
        assert same_chain(s, chain, s.get(ChainDeployment, 1))
        names = write_lost_records_again(s, chain)
    assert f"payment of claim {paid}" in names and f"rejection of claim {old}" in names and any(n.startswith("policy") for n in names)
    assert other.get(f"/claims/{paid}")["status"] == "pending"           # never shown as paid while it is not
    settle()
    with session_scope() as s:
        chain.deploy(s)
        assert write_lost_records_again(s, chain) == []
    assert [claim_row(db, c).status for c in (old, paid, waiting)] == ["rejected", "approved", "rejected"]
    for code in (old, paid, waiting):
        assert officer.get(f"/claims/{code}/verify")["state"] == "matches", code
    assert chain.token_balance(wallet(db, paid)) == 700 * RUPEE and numbers == (claim_row(db, paid).decision.transaction_number, claim_row(db, old).decision.transaction_number)
    assert db.scalar(select(func.count()).select_from(BankTransaction).where(BankTransaction.claim_id == claim_row(db, paid).id)) == 1
    assert db.scalar(select(func.count()).select_from(Notification)) == told + 1          # only the new decision, nothing twice


@pytest.mark.parametrize("what", ["claim", "payment", "scan"])
def test_verify_gives_no_false_alarm_while_the_worker_finishes_something(farmer, officer, what, monkeypatch):
    chain, steps = get_chain(), []
    if what == "scan":
        code = farmer.claim(files=[farmer.upload()["id"], farmer.upload(aerial(0.3), "aerial", image_type="colour")["id"]])["code"]
        settle()
    elif what == "payment":
        code = recorded(farmer)
        officer.post(f"/claims/{code}/approve", json={"amount": 100 * RUPEE})
    else:
        code = farmer.claim()["code"]

    def meanwhile(real):
        def call(*args):
            result = real(*args)
            if not steps:
                steps.append(1)
                run_scans() if what == "scan" else settle()
            return result
        return call
    name = "read_policy" if what == "scan" else "check_same"
    monkeypatch.setattr(chain, name, meanwhile(getattr(chain, name)))
    seen = officer.get(f"/claims/{code}/verify")
    assert steps and seen["state"] == "matches", seen["changed"]
    settle()


def test_evidence_that_was_waiting_during_an_update_is_accepted(farmer, officer, db):
    """Before December 2026 the fingerprint of the details did not include the moment of sending."""
    code = recorded(farmer)
    officer.post(f"/claims/{code}/aerial", 201, files={"file": ("a.png", aerial(0.6))}, data={"image_type": "colour"})
    run_scans()
    row = claim_row(db, code)
    row.details_hash = Evidence(row).details_hash(with_time=False)
    db.commit()
    settle()
    assert officer.get(f"/claims/{code}/verify")["state"] == "matches" and officer.get(f"/claims/{code}")["not_recorded"] is None


def test_minus_zero_is_no_change(farmer, officer, monkeypatch):
    code, real = recorded(farmer), worker.finish_scan
    officer.post(f"/claims/{code}/aerial", 201, files={"file": ("a.png", aerial(0.6))}, data={"image_type": "colour"})

    def finish(scan_id, *, result=None, **rest):
        if result:
            result["looks_like"]["signal"] = -0.0                        # PostgreSQL stores 0.0
        return real(scan_id, result=result, **rest)
    monkeypatch.setattr(worker, "finish_scan", finish)
    run_scans()
    settle()
    assert officer.get(f"/claims/{code}/verify")["state"] == "matches"


def test_the_bank_entry_waits_when_the_account_was_changed_after_the_payment_was_sent(farmer, officer, db):
    code = recorded(farmer)
    officer.post(f"/claims/{code}/approve", json={"amount": 300 * RUPEE})
    good, real = claim_row(db, code).account_number, worker.Work.finish

    def power_cut(self, receipt):
        raise RuntimeError("power cut")
    with pytest.MonkeyPatch.context() as m, session_scope() as s, pytest.raises(RuntimeError):
        m.setattr(worker.Work, "finish", power_cut)                      # paid on the chain, not yet noted in the database
        worker.run_chain_job(s, job_for(s, code, "approve"))
    assert worker.Work.finish is real
    edit(db, "update claims set account_number = '999999999999' where code = :c", c=code)
    for _ in range(2):
        with session_scope() as s:
            assert not worker.do_chain_job(s, job_for(s, code, "approve"))
    assert claim_row(db, code).status == "processing"
    assert len([n for n in officer.get("/notifications")["items"] if code in n["title"] and "bank payment waits" in n["body"]]) == 1
    other = Farmer().claim()["code"]                                     # nobody else has to wait for it
    for _ in range(3):
        with session_scope() as s:
            if job := worker.next_chain_job(s):
                worker.do_chain_job(s, job)
    assert claim_row(db, other).chain_state == "recorded"
    edit(db, "update claims set account_number = :a where code = :c", a=good, c=code)
    settle()
    assert claim_row(db, code).status == "approved" and officer.get(f"/claims/{code}/verify")["state"] == "matches"
    assert get_chain().token_balance(wallet(db, code)) == 300 * RUPEE
