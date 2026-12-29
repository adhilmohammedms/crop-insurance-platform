import threading

import pytest
from app import worker
from app.db import session_scope
from app.models import BankTransaction, ChainJob, Decision
from app.services.chain import get_chain
from conftest import Farmer, claim_row, days_back, error, make_officer, photo, settle
from sqlalchemy import func, select, text, update

RUPEE = 100


def recorded(farmer, **over) -> str:
    code = farmer.claim(**over)["code"]
    settle()
    return code


def wallet(db, code) -> str:
    return claim_row(db, code).farmer.wallet


def test_approval_pays_once_and_writes_the_same_bank_entry(farmer, officer, db):
    code = recorded(farmer)
    chain, before = get_chain(), get_chain().insurer_balance()
    seen = officer.get(f"/claims/{code}")["evidence_version"]
    answer = officer.post(f"/claims/{code}/approve", json={"amount": 50_000 * RUPEE, "seen": seen})
    assert answer["status"] == "processing"
    shown = farmer.get(f"/claims/{code}")
    assert shown["status"] == "pending" and "decision" not in shown and shown["amount"] is None      # not before the chain confirms
    settle()
    shown = farmer.get(f"/claims/{code}")
    assert shown["status"] == "approved" and shown["decision"]["amount"] == 50_000 * RUPEE
    assert shown["decision"]["transaction_number"].startswith("TXN") and shown["decision"]["at"]
    assert chain.token_balance(wallet(db, code)) == 50_000 * RUPEE
    assert chain.insurer_balance() == before - 50_000 * RUPEE
    bank = db.scalar(select(BankTransaction).where(BankTransaction.transaction_number == shown["decision"]["transaction_number"]))
    assert (bank.amount, bank.chain_tx) == (50_000 * RUPEE, shown["decision"]["tx"])
    assert farmer.get("/home")["policies"][0]["remaining"] == 70_000 * RUPEE
    note = farmer.get("/notifications")["items"][0]
    assert note["kind"] == "approved" and "₹50,000" in note["title"] and note["claim"] == code


def test_rejection_reaches_the_farmer_and_can_be_corrected(farmer, officer):
    code = recorded(farmer)
    for form in ({"reason_type": "form_error", "reason_text": "  "}, {"reason_type": "because", "reason_text": "long enough text"}):
        officer.post(f"/claims/{code}/reject", 422, json=form)
    officer.post(f"/claims/{code}/reject", json={"reason_type": "form_error", "reason_text": "The date does not fit the photos."})
    settle()
    shown = farmer.get(f"/claims/{code}")
    assert shown["status"] == "rejected" and shown["decision"]["reason_text"] == "The date does not fit the photos."
    assert farmer.get("/notifications")["items"][0]["kind"] == "rejected"

    kept = shown["files"][0]["id"]
    again = farmer.claim(previous_code=code, files=[kept, farmer.upload()["id"]])
    assert again["previous_code"] == code and len(again["files"]) == 2
    farmer.get(again["files"][0]["preview"].removeprefix("/api/farmer"))
    settle()
    assert farmer.get(f"/claims/{code}")["corrected_by"] == again["code"]
    assert farmer.get(f"/claims/{again['code']}")["chain_state"] == "recorded"
    assert farmer.get(f"/claims/{again['code']}/verify")["state"] == "matches"
    reused = next(c for c in officer.get(f"/claims/{again['code']}")["checks"] if c["code"] == "reused")
    assert reused["status"] == "ok"                                     # the farmer's own earlier claim does not count
    assert error(farmer.claim(409, previous_code=code, damage_at=days_back(6)))["code"] == "already_corrected"
    assert error(farmer.claim(409, previous_code=again["code"], damage_at=days_back(7)))["code"] == "not_rejected"


def test_amount_limits(farmer, officer):
    code = recorded(farmer)
    for amount, name in ((120_000 * RUPEE + 1, "above_coverage"), (0, "check_form"), (-5, "check_form")):
        assert error(officer.post(f"/claims/{code}/approve", 422, json={"amount": amount}))["code"] == name
    officer.post(f"/claims/{code}/approve", json={"amount": 100_000 * RUPEE})
    second = recorded(farmer, damage_at=days_back(9))                   # the first is already deducted
    answer = error(officer.post(f"/claims/{second}/approve", 422, json={"amount": 20_001 * RUPEE}))
    assert answer["remaining"] == 20_000 * RUPEE and "₹20,000" in answer["message"]
    officer.post(f"/claims/{second}/approve", json={"amount": 20_000 * RUPEE})
    settle()
    assert farmer.get("/home")["policies"][0]["remaining"] == 0


def test_two_officers_at_the_same_moment(farmer, db):
    for round_ in range(3):
        code = recorded(farmer, damage_at=days_back(10 + round_))
        officers, answers = [make_officer(n) for n in ("A", "B", "C")], []
        jobs = [lambda o=officers[0]: answers.append(o.post(f"/claims/{code}/approve", None, json={"amount": 1000 * RUPEE})),
                lambda o=officers[1]: answers.append(o.post(f"/claims/{code}/approve", None, json={"amount": 2000 * RUPEE})),
                lambda o=officers[2]: answers.append(o.post(f"/claims/{code}/reject", None, json={"reason_type": "other", "reason_text": "Another view"}))]
        threads = [threading.Thread(target=j) for j in jobs]
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert sorted("error" in a for a in answers) == [False, True, True]
        assert {a["error"]["code"] for a in answers if "error" in a} == {"already_decided"}
        settle()
        assert claim_row(db, code).status in ("approved", "rejected")
        assert db.scalar(select(func.count()).select_from(Decision).where(Decision.claim_id == claim_row(db, code).id)) == 1


def test_double_click_on_approve_pays_once(farmer, officer, db):
    code, answers = recorded(farmer), []
    threads = [threading.Thread(target=lambda: answers.append(officer.post(f"/claims/{code}/approve", None, json={"amount": 700 * RUPEE}))) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert all(a.get("code") == code for a in answers)                  # every click gets the same good answer
    settle()
    assert get_chain().token_balance(wallet(db, code)) == 700 * RUPEE
    assert error(officer.post(f"/claims/{code}/approve", 409, json={"amount": 800 * RUPEE}))["code"] == "already_decided"


def test_insurer_balance_too_low(farmer, officer, db):
    """Stopped at the form when the chain can be asked, and by the contract itself when it could not."""
    code, chain = recorded(farmer), get_chain()
    vault, admin = chain.contract("PayoutVault"), chain.keys["admin"]
    from eth_account import Account
    total, address = chain.insurer_balance(), Account.from_key(admin).address
    chain.send_and_wait("admin", call=vault.functions.withdraw(address, total - 500 * RUPEE))
    try:
        assert error(officer.post(f"/claims/{code}/approve", 409, json={"amount": 501 * RUPEE}))["code"] == "insurer_balance"
        from app.services import claims as rules
        from app.models import User
        with session_scope() as s:
            rules.approve(s, s.scalar(select(User).where(User.login == officer.login)), code, 501 * RUPEE, None, None)
        settle()
        shown = officer.get(f"/claims/{code}")
        assert shown["status"] == "pending" and shown["remaining"] == 120_000 * RUPEE          # taken back, nothing paid
        note = officer.get("/notifications")["items"][0]
        assert "not have enough money" in note["body"] and note["claim"] == code
        assert "decision" not in farmer.get(f"/claims/{code}")
        assert chain.token_balance(wallet(db, code)) == 0
    finally:
        chain.send_and_wait("admin", call=chain.contract("TestRupee").functions.transfer(chain.addresses["PayoutVault"], total - 500 * RUPEE))
    officer.post(f"/claims/{code}/approve", json={"amount": 501 * RUPEE})
    settle()
    assert farmer.get(f"/claims/{code}")["status"] == "approved"


# ---------------------------------------------------------------- the chain is down, or everything stops halfway

def test_claim_and_decision_wait_while_the_chain_is_down(farmer, officer, request):
    old = recorded(farmer, damage_at=days_back(12))
    chain_down = request.getfixturevalue("chain_down")
    code = farmer.claim()["code"]
    with session_scope() as s, pytest.raises(worker.ChainDown):
        worker.run_chain_job(s, worker.next_chain_job(s))
    assert farmer.get(f"/claims/{code}")["chain_state"] == "waiting"
    assert farmer.get(f"/claims/{code}/verify")["state"] == "waiting"
    assert error(farmer.get(f"/claims/{old}/verify", 503))["code"] == "chain_down"
    assert officer.get("/system")["chain"]["state"] == "down"
    officer.post(f"/claims/{code}/approve", json={"amount": 100 * RUPEE})
    assert farmer.get(f"/claims/{code}")["status"] == "pending"
    chain_down()                                                        # back again
    settle()
    assert farmer.get(f"/claims/{code}")["status"] == "approved"


class Crash(Exception):
    """Stands for the power going out."""


def job_for(s, code, kind) -> ChainJob:
    s.execute(update(ChainJob).values(next_try_at=func.now()))
    job = worker.next_chain_job(s)
    assert job.kind == kind
    return job


@pytest.mark.parametrize("moment", ["before sending", "after sending", "after confirmation"])
def test_restart_in_the_middle_of_a_payment(farmer, officer, db, monkeypatch, moment):
    code, chain = recorded(farmer), get_chain()
    officer.post(f"/claims/{code}/approve", json={"amount": 900 * RUPEE})
    real_send, real_finish = chain.broadcast, worker.Work.finish

    def crash_before(sent):
        raise Crash

    def crash_after(sent):
        real_send(sent)
        raise Crash

    def crash_finish(self, receipt):
        raise Crash

    with monkeypatch.context() as m:
        if moment == "after confirmation":
            m.setattr(worker.Work, "finish", crash_finish)
        else:
            m.setattr(chain, "broadcast", crash_before if moment == "before sending" else crash_after)
        with pytest.raises(Crash), session_scope() as s:
            worker.run_chain_job(s, job_for(s, code, "approve"))
    assert claim_row(db, code).status == "processing"
    assert farmer.get(f"/claims/{code}")["status"] == "pending"
    assert worker.Work.finish is real_finish

    settle()                                                            # after the restart
    shown = farmer.get(f"/claims/{code}")
    assert shown["status"] == "approved" and shown["decision"]["tx"].startswith("0x")
    assert chain.token_balance(wallet(db, code)) == 900 * RUPEE         # exactly once
    assert db.scalar(select(func.count()).select_from(BankTransaction).where(BankTransaction.claim_id == claim_row(db, code).id)) == 1
    assert farmer.get(f"/claims/{code}/verify")["state"] == "matches"


def test_a_lost_database_note_does_not_pay_twice(farmer, officer, db):
    """Even if the saved transaction disappeared (restored backup), the chain is asked first."""
    code = recorded(farmer)
    officer.post(f"/claims/{code}/approve", json={"amount": 300 * RUPEE})
    settle()
    row = claim_row(db, code)
    tx = row.decision.chain_tx
    db.execute(text("delete from bank_transactions where claim_id = :i"), {"i": row.id})
    db.execute(update(ChainJob).where(ChainJob.claim_id == row.id, ChainJob.kind == "approve").values(state="waiting", tx_hash=None, raw_tx=None))
    row.status = "processing"
    db.commit()
    settle()
    assert claim_row(db, code).status == "approved" and claim_row(db, code).decision.chain_tx == tx
    assert get_chain().token_balance(wallet(db, code)) == 300 * RUPEE


# ---------------------------------------------------------------- verify

def test_verify_shows_every_kind_of_tampering(farmer, officer, db):
    code = recorded(farmer)
    officer.post(f"/claims/{code}/approve", json={"amount": 5_000 * RUPEE})
    settle()
    clean = officer.get(f"/claims/{code}/verify")
    assert clean["state"] == "matches" and len(clean["rows"]) >= 20

    for table, column, value, label in (
        ("claims", "cause", "'fire'", "Cause"), ("claims", "damage_bps", "9900", "Damage"), ("claims", "account_number", "'111111111111'", "Bank account"),
        ("claims", "description", "'Something else happened here.'", "Description and flood map"),
        ("claims", "damage_at", "damage_at - interval '3 days'", "Date of damage"), ("claims", "status", "'rejected'", "Status"),
        ("decisions", "amount", "9900000", "Approved amount"), ("decisions", "transaction_number", "'TXN-FAKE'", "Transaction number"),
        ("bank_transactions", "amount", "1", "Bank transaction amount"), ("bank_transactions", "to_account", "'222222222222'", "Paid to account"),
    ):
        key = "id" if table == "claims" else "claim_id"
        where = {"i": claim_row(db, code).id}
        old = db.scalar(text(f"select {column} from {table} where {key} = :i"), where)
        db.execute(text(f"update {table} set {column} = {value} where {key} = :i"), where)
        db.commit()
        result = officer.get(f"/claims/{code}/verify")
        assert result["state"] == "changed" and label in result["changed"], (table, column, result["changed"])
        db.execute(text(f"update {table} set {column} = :v where {key} = :i"), {**where, "v": old})
        db.commit()
    assert officer.get(f"/claims/{code}/verify")["state"] == "matches"

    from app.services import files as store
    path = store.absolute(claim_row(db, code).files[0].path)
    original = path.read_bytes()
    path.write_bytes(photo())                                           # a swapped photo on the disk
    assert officer.get(f"/claims/{code}/verify")["changed"] == ["Photos (1)"]
    path.write_bytes(original)
    farmer.get(f"/claims/{code}/verify")


def test_nothing_personal_is_written_on_the_chain(db):
    person = Farmer(name="Zebulon Quixote", village="Hiddenville", account_name="Zebulon Quixote")
    code = recorded(person, description="A very private description of the damage")
    boss = make_officer("Officer Secretname")
    boss.post(f"/claims/{code}/reject", json={"reason_type": "other", "reason_text": "Private reason for this farmer"})
    settle()
    w3 = get_chain().w3
    written = b"".join(bytes(tx["input"]) for n in range(w3.eth.block_number + 1) for tx in w3.eth.get_block(n, True)["transactions"])
    assert code.encode() in written and b"other" in written             # the search itself works
    for secret in ("Zebulon", "Hiddenville", person.form["phone"], person.form["account_number"], "private description", "Private reason", "Secretname"):
        assert secret.encode() not in written, secret
