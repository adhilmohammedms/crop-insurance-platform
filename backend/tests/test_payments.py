import threading

import pytest
from app import worker
from app.db import session_scope
from app.models import BankTransaction, ChainJob, Decision
from app.models import Farmer as FarmerRow
from app.services.chain import get_chain
from conftest import Farmer, aerial, claim_row, days_back, edit, error, job_for, make_officer, photo, recorded, run_scans, settle, wallet
from sqlalchemy import func, select, text, update

RUPEE = 100
DETAILS = "Description, time of sending and flood map"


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
    for either in (code, old):                                          # it cannot be compared, so it does not claim anything
        assert error(farmer.get(f"/claims/{either}/verify", 503))["code"] == "chain_down"
    assert officer.get("/system")["chain"]["state"] == "down"
    officer.post(f"/claims/{code}/approve", json={"amount": 100 * RUPEE})
    assert farmer.get(f"/claims/{code}")["status"] == "pending"
    chain_down()                                                        # back again
    assert farmer.get(f"/claims/{code}/verify")["state"] == "waiting"
    settle()
    assert farmer.get(f"/claims/{code}")["status"] == "approved"


class Crash(Exception):
    """Stands for the power going out."""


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
        ("claims", "description", "'Something else happened here.'", DETAILS),
        ("claims", "damage_at", "damage_at - interval '3 days'", "Date of damage"), ("claims", "status", "'rejected'", "Status"),
        ("decisions", "amount", "9900000", "Approved amount"), ("decisions", "transaction_number", "'TXN-FAKE'", "Transaction number"),
        ("claims", "submitted_at", "submitted_at - interval '20 days'", DETAILS), ("claims", "chain_at", "chain_at - interval '2 days'", "Recorded on"),
        ("claims", "chain_tx", "'0x" + "ab" * 32 + "'", "Transaction of the claim"), ("claim_files", "latitude", "1.5", "Photos and images (1)"),
        ("claim_files", "taken_at", "now()", "Photos and images (1)"), ("claim_files", "shown_sha256", "null", "Photos and images (1)"),
        ("decisions", "chain_at", "now()", "Date of the decision"), ("bank_transactions", "transaction_number", "'TXN-OTHER'", "Bank: transaction number"),
        ("bank_transactions", "at", "now() + interval '1 day'", "Bank: date"), ("bank_transactions", "chain_tx", "'0x" + "cd" * 32 + "'", "Transaction of the payment"),
        ("claims", "status", "'processing'", "Status"), ("claims", "status", "'pending'", "Status"), ("claims", "chain_state", "'waiting'", "Recorded on the blockchain"),
        ("claims", "chain_state", "'failed'", "Recorded on the blockchain"), ("policies", "trigger_bps", "100", "Policy: pays from"),
        ("policies", "product_code", "'TOTAL-CARE'", "Policy: type"), ("policies", "sum_insured", "99900000", "Policy: amount covered"),
        ("policies", "end_date", "end_date + 30", "Policy: last day"),
        ("bank_transactions", "amount", "1", "Bank: amount"), ("bank_transactions", "to_account", "'222222222222'", "Bank: paid to account"),
    ):
        key = "claim_id" if table in ("decisions", "bank_transactions", "claim_files") else "id"
        where = {"i": claim_row(db, code).policy_id if table == "policies" else claim_row(db, code).id}
        old = db.scalar(text(f"select {column} from {table} where {key} = :i"), where)
        db.execute(text(f"update {table} set {column} = {value} where {key} = :i"), where)
        db.commit()
        result = officer.get(f"/claims/{code}/verify")
        assert result["state"] == "changed" and label in result["changed"], (table, column, result["changed"])
        db.execute(text(f"update {table} set {column} = :v where {key} = :i"), {**where, "v": old})
        db.commit()
    assert officer.get(f"/claims/{code}/verify")["state"] == "matches"

    from app.services import files as store
    file = claim_row(db, code).files[0]
    for path in (store.absolute(file.path), store.shown_path(file, "preview"), store.shown_path(file, "thumb")):
        original = path.read_bytes()
        path.write_bytes(photo())                                       # a swapped photo on the disk, or a swapped preview
        assert officer.get(f"/claims/{code}/verify")["changed"] == ["Photos and images (1)"]
        path.write_bytes(original)
    rows = {r["label"]: r for r in farmer.get(f"/claims/{code}/verify")["rows"]}
    assert rows["Decided by"]["database"] == "Insurance officer" and officer.login not in str(rows)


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


# ---------------------------------------------------------------- somebody edits the database

def test_new_evidence_does_not_make_an_earlier_edit_official(farmer, officer, db):
    """Changing a waiting claim in the database and then adding an image must not write the change on the chain."""
    code = recorded(farmer)
    before = get_chain().read_claim(code)
    edit(db, "update claims set description = 'The whole field is gone, pay everything.' where code = :c", c=code)
    officer.post(f"/claims/{code}/aerial", 201, files={"file": ("a.png", aerial(0.6))}, data={"image_type": "colour"})
    run_scans()
    settle()
    after = get_chain().read_claim(code)
    assert (after["details_hash"], after["photos_hash"], after["damage_bps"]) == (before["details_hash"], before["photos_hash"], before["damage_bps"])
    assert DETAILS in officer.get(f"/claims/{code}/verify")["changed"]
    shown = officer.get(f"/claims/{code}")
    assert "no longer matches" in officer.get("/notifications")["items"][0]["body"] and shown["not_recorded"] == "DataChanged"
    assert error(officer.post(f"/claims/{code}/approve", 409, json={"amount": 100}))["code"] == "record_changed"

    edit(db, "update claims set description = :d where code = :c", c=code, d="The river came over the bank and the field is under water.")   # repaired
    officer.post(f"/claims/{code}/record")
    settle()
    assert officer.get(f"/claims/{code}/verify")["state"] == "matches" and officer.get(f"/claims/{code}")["not_recorded"] is None
    assert get_chain().read_claim(code)["damage_bps"] > 5900
    assert error(officer.post(f"/claims/{code}/record", 409))["code"] == "nothing_to_repeat"


def test_an_edited_flood_result_is_noticed_even_after_another_check(farmer, officer, db):
    image = farmer.upload(aerial(0.3), "aerial", image_type="colour")
    code = farmer.claim(files=[farmer.upload()["id"], image["id"]])["code"]
    run_scans()
    settle()
    real = claim_row(db, code).damage_bps
    edit(db, "update claims set damage_bps = damage_bps + 1 where code = :c", c=code)                      # still in the same range on the screen
    row = next(r for r in officer.get(f"/claims/{code}/verify")["rows"] if r["label"] == "Damage")
    assert (row["database"], row["blockchain"], row["same"]) == (f"{(real + 1) / 100:.2f}%", f"{real / 100:.2f}%", False)
    edit(db, "update scans set flood_bps = 9500 where claim_id = (select id from claims where code = :c)", c=code)
    edit(db, "update claims set damage_bps = 9500 where code = :c", c=code)
    assert {DETAILS, "Damage"} <= set(officer.get(f"/claims/{code}/verify")["changed"])
    officer.post(f"/claims/{code}/scan", 202, json={"file_id": image["id"], "outline": [[0, 0], [1, 0], [1, 1]]})
    run_scans()
    settle()
    assert get_chain().read_claim(code)["damage_bps"] < 3200 and officer.get(f"/claims/{code}/verify")["state"] == "changed"


def test_verify_while_new_evidence_is_on_its_way(farmer, officer):
    code = recorded(farmer)
    officer.post(f"/claims/{code}/aerial", 201, files={"file": ("a.png", aerial(0.6))}, data={"image_type": "colour"})
    run_scans()
    waiting = officer.get(f"/claims/{code}/verify")                     # nothing was changed, so no false alarm
    assert waiting["state"] == "matches" and any("new evidence" in r["blockchain"] for r in waiting["rows"])
    settle()
    assert not any("new evidence" in r["blockchain"] for r in officer.get(f"/claims/{code}/verify")["rows"])


def test_nothing_is_paid_when_the_account_was_changed(farmer, officer, db):
    code = recorded(farmer)
    edit(db, "update claims set account_number = '123123123123' where code = :c", c=code)
    assert error(officer.post(f"/claims/{code}/approve", 409, json={"amount": 100 * RUPEE}))["code"] == "record_changed"
    edit(db, "update claims set account_number = :a where code = :c", c=code, a=farmer.form["account_number"])
    officer.post(f"/claims/{code}/approve", json={"amount": 100 * RUPEE})
    edit(db, "update claims set account_number = '123123123123' where code = :c", c=code)       # after the click, before the payment
    settle()
    assert claim_row(db, code).status == "pending" and get_chain().token_balance(wallet(db, code)) == 0
    assert "no longer matches" in officer.get("/notifications")["items"][0]["body"]
    officer.post(f"/claims/{code}/reject", json={"reason_type": "other", "reason_text": "The record was changed"})
    settle()
    assert farmer.get(f"/claims/{code}")["status"] == "rejected"        # a rejection stays possible


# ---------------------------------------------------------------- database and blockchain do not fit together

def test_a_different_record_with_the_same_number_is_never_taken_for_ours(farmer, officer, db):
    """An older database gives a number again that the chain has already used."""
    first, other = recorded(farmer), Farmer()
    second = other.claim()["code"]
    row = claim_row(db, second)
    settle()
    edit(db, "update claims set code = 'CLM-X' where code = :c", c=first)
    edit(db, "update claims set code = :new, chain_state = 'waiting' where id = :i", new=first, i=row.id)
    edit(db, "update chain_jobs set state = 'waiting', tx_hash = null where claim_id = :i and kind = 'claim'", i=row.id)
    settle()
    row = claim_row(db, first)
    assert row.farmer.phone == other.form["phone"] and row.chain_state == "failed"               # not "recorded"
    assert officer.get(f"/claims/{first}/verify")["state"] == "changed"
    assert error(officer.post(f"/claims/{first}/approve", 409, json={"amount": 100}))["code"] in ("not_on_chain", "record_changed")


def test_a_decision_the_database_forgot_is_taken_from_the_chain(farmer, officer, db):
    """The claim was approved and paid, then an older backup was restored and another officer decides again."""
    code = recorded(farmer)
    officer.post(f"/claims/{code}/approve", json={"amount": 700 * RUPEE})
    settle()
    row = claim_row(db, code)
    number, tx = row.decision.transaction_number, row.decision.chain_tx
    for statement in ("delete from bank_transactions where claim_id = :i", "delete from decisions where claim_id = :i",
                      "delete from chain_jobs where claim_id = :i and kind = 'approve'"):
        edit(db, statement, i=row.id)
    edit(db, "update claims set status = 'pending' where id = :i", i=row.id)
    assert "Status" in officer.get(f"/claims/{code}/verify")["changed"]
    late = make_officer("Late")
    late.post(f"/claims/{code}/reject", json={"reason_type": "other", "reason_text": "I did not know about the payment"})
    settle()
    row = claim_row(db, code)
    assert (row.status, row.decision.amount, row.decision.transaction_number, row.decision.chain_tx) == ("approved", 700 * RUPEE, number, tx)
    assert get_chain().token_balance(wallet(db, code)) == 700 * RUPEE and "already decided" in late.get("/notifications")["items"][0]["title"]
    assert officer.get(f"/claims/{code}/verify")["state"] == "matches"


def test_a_replaced_chain_or_an_old_database_stops_everything(farmer, officer, db):
    from app.models import ChainDeployment
    from app.services.chain import ChainMismatch
    code, chain = recorded(farmer), get_chain()
    row = db.get(ChainDeployment, 1)
    good = row.anchor_hash
    assert good and row.problem is None

    row.anchor_hash = "0x" + "11" * 32                                   # what a new, empty chain would look like
    db.commit()
    with pytest.raises(ChainMismatch) as problem, session_scope() as s:
        chain.deploy(s)
    worker.note_mismatch(str(problem.value))
    assert officer.get("/system")["chain"]["state"] == "mismatch"
    assert error(farmer.get(f"/claims/{code}/verify", 503))["code"] == "chain_mismatch"
    assert error(officer.post(f"/claims/{code}/approve", 503, json={"amount": 100}))["code"] == "chain_mismatch"
    db.refresh(row)
    row.anchor_hash = good                                               # the right chain is back
    db.commit()
    with session_scope() as s:
        chain.deploy(s)
    assert officer.get("/system")["chain"]["state"] == "ready"

    counts = chain.records()
    with pytest.MonkeyPatch.context() as m, session_scope() as s:
        m.setattr(chain, "records", lambda: (counts[0], 10**6))          # the chain knows more claims than the database
        with pytest.raises(ChainMismatch):
            chain.deploy(s)
    db.refresh(row)
    kept = {c.key: getattr(row, c.key) for c in ChainDeployment.__table__.columns}
    db.delete(row)                                                       # an empty database next to a used chain
    db.commit()
    try:
        with pytest.raises(ChainMismatch), session_scope() as s:
            chain.deploy(s)
    finally:
        db.add(ChainDeployment(**kept))
        db.commit()


def test_a_refused_claim_gives_the_decision_back(farmer, officer, db, monkeypatch):
    code = farmer.claim()["code"]
    officer.post(f"/claims/{code}/approve", json={"amount": 100 * RUPEE})                        # decided before it was recorded
    real = worker.Work.call
    with monkeypatch.context() as m:
        m.setattr(worker.Work, "call", lambda self: get_chain().contract("ClaimManager").functions.submitClaim(
            (code, "PLC-NOWHERE", "F", "c", "c", 1, 1, 1, b"1" * 32, b"1" * 32, b"1" * 32, "")) if self.job.kind == "claim" else real(self))
        settle()
    shown = officer.get(f"/claims/{code}")
    assert shown["status"] == "pending" and shown["chain_state"] == "failed" and shown["not_recorded"] == "UnknownPolicy"
    assert error(officer.post(f"/claims/{code}/approve", 409, json={"amount": 100}))["code"] == "not_on_chain"
    officer.post(f"/claims/{code}/record")
    settle()
    assert farmer.get(f"/claims/{code}")["chain_state"] == "recorded"


def test_one_broken_job_does_not_stop_the_others(farmer, db, monkeypatch):
    settle()
    bad, good = farmer.claim()["code"], Farmer().claim()["code"]
    real = worker.Work.already_done
    bad_id = claim_row(db, bad).id

    def broken(self):
        if self.job.claim_id == bad_id:
            raise RuntimeError("a mistake in the program")
        return real(self)
    monkeypatch.setattr(worker.Work, "already_done", broken)
    for _ in range(12):
        with session_scope() as s:
            job = worker.next_chain_job(s)
            if job:
                worker.do_chain_job(s, job)
    assert claim_row(db, good).chain_state == "recorded" and claim_row(db, bad).chain_state == "waiting"
    monkeypatch.setattr(worker.Work, "already_done", real)
    settle()
    assert claim_row(db, bad).chain_state == "recorded"


def test_the_worker_gives_its_lock_back_after_a_crash(monkeypatch):
    """A lock that stays on a pooled connection would stop all blockchain work until a restart."""
    from app.db import engine
    monkeypatch.setattr(worker, "next_chain_job", lambda db: 1 / 0)
    worker.stopping.clear()
    with pytest.raises(ZeroDivisionError):
        worker.chain_loop()
    with engine().connect() as c:
        assert c.scalar(select(func.pg_try_advisory_lock(worker.CHAIN_LOCK)))
        c.scalar(select(func.pg_advisory_unlock(worker.CHAIN_LOCK)))


def test_a_payment_is_shown_as_paid_only_when_it_is(farmer, officer):
    code = recorded(farmer)
    officer.post(f"/claims/{code}/approve", json={"amount": 400 * RUPEE})
    assert farmer.get("/home")["policies"][0]["used"] == 0 and officer.get(f"/claims/{code}")["remaining"] == 119_600 * RUPEE
    settle()
    assert farmer.get("/home")["policies"][0]["used"] == 400 * RUPEE


def test_a_decision_needs_the_version_that_was_seen(farmer, officer):
    code = recorded(farmer)
    assert error(officer.post(f"/claims/{code}/approve", 422, json={"amount": 100, "seen": ""}))["message"].startswith("Please open the claim again")
    officer.post(f"/claims/{code}/reject", json={"reason_type": "other", "reason_text": "First text"})
    officer.post(f"/claims/{code}/reject", json={"reason_type": "other", "reason_text": "First text"})                  # a double click
    assert error(officer.post(f"/claims/{code}/reject", 409, json={"reason_type": "other", "reason_text": "Second text"}))["code"] == "already_decided"


def test_the_api_has_no_key_that_can_pay():
    import json as j
    import os
    from pathlib import Path
    folder = Path(os.environ["CROP_API_SECRETS_DIR"])
    assert sorted(p.name for p in folder.iterdir()) == ["db_password", "demo_passwords.json", "vapid_public.txt"]
    secret = j.loads((Path(os.environ["CROP_SECRETS_DIR"]) / "chain_keys.json").read_text())
    assert not [k for k in secret.values() for p in folder.iterdir() if k in p.read_text()]
    from app.services import push
    raw = push.vapid()
    assert (folder / "vapid_public.txt").read_text() == push.public_key() and raw


def test_the_worker_gives_a_farmer_the_test_rupee_account(db):
    """The API cannot work it out, and an account that somebody put there is not used."""
    from app.services.chain import farmer_wallet
    person = Farmer()
    row = db.scalar(select(FarmerRow).where(FarmerRow.phone == person.form["phone"]))
    assert row.wallet is None
    edit(db, "update farmers set wallet = :w where user_id = :i", w="0x" + "12" * 20, i=row.user_id)
    code = recorded(person)
    assert wallet(db, code) == farmer_wallet(row.number) and get_chain().read_policy(claim_row(db, code).policy.code)["farmer"] == wallet(db, code)
