import uuid

from app import worker
from app.db import session_scope
from app.models import PushSubscription, Scan
from app.services import files as store
from app.services import push
from app.services.chain import get_chain
from app.services.verify import estimate
from conftest import Farmer, aerial, claim_row, days_back, error, photo, run_scans, settle
from sqlalchemy import select


def test_flood_check_before_sending(farmer, officer, db):
    image = farmer.upload(aerial(0.4), "aerial", image_type="colour")
    scan = farmer.post(f"/files/{image['id']}/scan", 202, json={})
    assert scan["state"] == "queued" and "flood_percent" not in scan
    assert farmer.post(f"/files/{image['id']}/scan", 202, json={})["id"] == scan["id"]             # a second tap is the same check
    run_scans()
    done = farmer.get(f"/scans/{scan['id']}")
    assert done["state"] == "done" and abs(done["flood_percent"] - 40) < 0.5 and done["experimental"] is True
    for picture in (done["photo"], done["map"]):
        assert farmer.get(picture.removeprefix("/api/farmer")).headers["content-type"] == "image/jpeg"
        Farmer().get(picture.removeprefix("/api/farmer"), 404)
    code = farmer.claim(files=[farmer.upload()["id"], image["id"]])["code"]
    settle()
    assert abs(farmer.get(f"/claims/{code}")["damage_percent"] - 40) < 0.5
    record = get_chain().read_claim(code)
    assert record["damage_bps"] == claim_row(db, code).damage_bps
    damage = next(r for r in farmer.get(f"/claims/{code}/verify")["rows"] if r["label"] == "Damage")
    assert damage == {"label": "Damage", "database": "40–45%", "blockchain": "40–45%", "same": True}      # a range, like everywhere
    assert [estimate(bps) for bps in (0, 1, 499, 500, 1997, 2000, 4474, 9999, 10_000)] == [
        "0%", "0–5%", "0–5%", "5–10%", "15–20%", "20–25%", "40–45%", "95–100%", "95–100%"]
    shown = officer.get(f"/claims/{code}")
    assert shown["trigger"] == {"percent": 20.0, "reached": True}
    codes = {c["code"] for c in shown["checks"]}
    assert "paddy" in codes and "model_scale_unverified" in codes
    assert officer.get(f"/claims/{code}/verify")["state"] == "matches"


def test_claim_sent_while_the_check_is_running(farmer, officer):
    image = farmer.upload(aerial(0.1), "aerial", image_type="colour")
    farmer.post(f"/files/{image['id']}/scan", 202, json={"outline": [[0, 0], [0.5, 0], [0.5, 1], [0, 1]]})
    code = farmer.claim(files=[farmer.upload()["id"], image["id"]])["code"]
    settle()
    assert get_chain().read_claim(code)["damage_bps"] is None                                      # manual until there is a result
    assert error(officer.post(f"/claims/{code}/approve", 409, json={"amount": 100}))["code"] == "scan_running"
    run_scans()
    settle()
    assert get_chain().read_claim(code)["damage_bps"] == round(farmer.get(f"/claims/{code}")["damage_percent"] * 100) > 1900   # only the outlined half
    assert officer.get(f"/claims/{code}")["trigger"]["reached"] is (get_chain().read_claim(code)["damage_bps"] >= 2000)
    assert farmer.get(f"/claims/{code}/verify")["state"] == "matches"


def test_officer_adds_an_aerial_image_later(farmer, officer):
    code = farmer.claim()["code"]
    before = officer.get(f"/claims/{code}")
    assert before["damage_percent"] is None and before["trigger"]["reached"] is None
    officer.post(f"/claims/{code}/aerial", 201, files={"file": ("a.png", aerial(0.6))}, data={"image_type": "colour"})
    run_scans()
    settle()
    seen_by_farmer = farmer.get(f"/claims/{code}")
    assert abs(seen_by_farmer["damage_percent"] - 60) < 0.5
    farmer.get(seen_by_farmer["scans"][0]["map"].removeprefix("/api/farmer"))
    assert farmer.get("/notifications")["items"][0]["kind"] == "scan"
    assert get_chain().read_claim(code)["damage_bps"] > 5900
    stale = officer.post(f"/claims/{code}/approve", 409, json={"amount": 100, "seen": before["evidence_version"]})
    assert error(stale)["code"] == "evidence_changed"
    assert officer.get(f"/claims/{code}/verify")["state"] == "matches"


def test_other_causes_never_get_a_number(officer):
    person = Farmer(product_code="TOTAL-CARE")
    image = person.upload(aerial(0.8), "aerial", image_type="colour")
    person.post(f"/files/{image['id']}/scan", 202, json={})
    run_scans()
    code = person.claim(files=[person.upload()["id"], image["id"]], cause="drought")["code"]
    settle()
    assert person.get(f"/claims/{code}")["damage_percent"] is None and get_chain().read_claim(code)["damage_bps"] is None
    refused = officer.post(f"/claims/{code}/scan", 422, json={"file_id": person.get(f"/claims/{code}")["files"][0]["id"]})
    assert error(refused)["code"] == "manual_only"
    added = officer.post(f"/claims/{code}/aerial", 201, files={"file": ("a.png", aerial())}, data={"image_type": "colour"})
    assert not [s for s in added["scans"] if s["state"] != "done"]                                 # evidence only, no new check


def test_phone_photos_are_never_scanned(farmer):
    assert error(farmer.post(f"/files/{farmer.upload()['id']}/scan", 422, json={}))["code"] == "not_aerial"


def test_model_down_then_back(farmer, monkeypatch):
    from app.config import get_settings
    image = farmer.upload(aerial(0.3), "aerial", image_type="colour")
    scan = farmer.post(f"/files/{image['id']}/scan", 202, json={})["id"]
    with monkeypatch.context() as m:
        m.setattr(get_settings(), "model_url", "http://127.0.0.1:9")
        run_scans()
        waiting = farmer.get(f"/scans/{scan}")
        assert waiting["state"] == "queued" and "Trying again" in waiting["message"]
        code = farmer.claim(files=[farmer.upload()["id"], image["id"]])["code"]                    # the farmer is not held up
    with session_scope() as s:
        s.get(Scan, uuid.UUID(scan)).next_try_at = worker.now()
    run_scans()
    assert abs(farmer.get(f"/claims/{code}")["damage_percent"] - 30) < 0.5


def test_restart_during_a_check(farmer):
    image = farmer.upload(aerial(0.2), "aerial", image_type="colour")
    scan = farmer.post(f"/files/{image['id']}/scan", 202, json={})["id"]
    with session_scope() as s:
        assert str(worker.take_scan(s).id) == scan                                                 # taken, and then the power went out
    run_scans()
    assert farmer.get(f"/scans/{scan}")["state"] == "running"                                      # still inside the lease
    with session_scope() as s:
        s.get(Scan, uuid.UUID(scan)).lease_until = worker.now() - worker.LEASE
    run_scans()
    assert farmer.get(f"/scans/{scan}")["state"] == "done"


def test_officer_can_stop_a_check_and_decide(farmer, officer):
    code = farmer.claim()["code"]
    officer.post(f"/claims/{code}/aerial", 201, files={"file": ("a.png", aerial())}, data={"image_type": "infrared"})
    stopped = officer.post(f"/claims/{code}/scan/stop")
    assert stopped["scans"][0]["state"] == "failed"
    officer.post(f"/claims/{code}/reject", json={"reason_type": "other", "reason_text": "Decided without it"})
    settle()
    assert error(officer.post(f"/claims/{code}/aerial", 409, files={"file": ("a.png", aerial())}, data={"image_type": "colour"}))["code"] == "already_decided"
    assert farmer.get(f"/claims/{code}/verify")["state"] == "matches"


def test_corrected_claim_keeps_the_flood_result(farmer, officer):
    image = farmer.upload(aerial(0.5), "aerial", image_type="colour")
    farmer.post(f"/files/{image['id']}/scan", 202, json={})
    run_scans()
    code = farmer.claim(files=[farmer.upload()["id"], image["id"]])["code"]
    settle()
    officer.post(f"/claims/{code}/reject", json={"reason_type": "form_error", "reason_text": "Please correct the date"})
    settle()
    old = farmer.get(f"/claims/{code}")
    new = farmer.claim(previous_code=code, damage_at=days_back(4), files=[f["id"] for f in old["files"]])
    assert new["damage_percent"] == old["damage_percent"]
    farmer.get(new["scans"][0]["map"].removeprefix("/api/farmer"))
    settle()
    assert farmer.get(f"/claims/{new['code']}/verify")["state"] == "matches"


def test_a_flood_image_is_always_checked(farmer, officer):
    """Even when the app did not ask for it: a new image, and an old one whose cause was corrected to flood."""
    image = farmer.upload(aerial(0.3), "aerial", image_type="colour")
    code = farmer.claim(files=[farmer.upload()["id"], image["id"]], cause="storm")["code"]
    settle()
    assert farmer.get(f"/claims/{code}")["scans"] == []                                            # storm is never measured
    officer.post(f"/claims/{code}/reject", json={"reason_type": "form_error", "reason_text": "This looks like a flood"})
    settle()
    files = [f["id"] for f in farmer.get(f"/claims/{code}")["files"]]
    new = farmer.claim(previous_code=code, files=files, cause="flood")["code"]
    run_scans()
    settle()
    assert abs(farmer.get(f"/claims/{new}")["damage_percent"] - 30) < 0.5
    assert farmer.get(f"/claims/{new}/verify")["state"] == "matches"


def test_phone_notifications(farmer, officer, monkeypatch):
    assert len(farmer.get("/push/key")["key"]) > 80
    address = {"endpoint": "https://fcm.googleapis.com/fcm/send/" + uuid.uuid4().hex, "keys": {"p256dh": "k", "auth": "a"}, "expirationTime": None}
    for wrong in ("http://fcm.googleapis.com/x", "https://inside.example/x", "https://127.0.0.1/x", "https://fcm.googleapis.com.evil.example/x",
                  "https://fcm.googleapis.com:8000/x", "https://a@fcm.googleapis.com/x"):
        farmer.post("/push", 422, json={**address, "endpoint": wrong})
    for n in range(12):                                                                            # old phones are forgotten
        farmer.post("/push", 204, json={**address, "endpoint": f"https://web.push.apple.com/{uuid.uuid4().hex}"})
    farmer.post("/push", 204, json=address)
    code = farmer.claim(files=[farmer.upload(photo())["id"]])["code"]
    officer.post(f"/claims/{code}/approve", json={"amount": 12_345_00})
    settle()
    sent = []
    with session_scope() as s:
        from app.models import User
        assert len(s.scalars(select(PushSubscription).join(User, User.id == PushSubscription.user_id).where(User.login == farmer.form["phone"])).all()) == 10
    monkeypatch.setattr(push, "webpush", lambda target, body, **k: sent.append((target["endpoint"], body)))
    with session_scope() as s:
        from app.models import Claim, Notification
        note = s.scalar(select(Notification).join(Claim).where(Claim.code == code, Notification.kind == "approved"))
        push.deliver(s, note)
        assert note.push_state == "sent"
    assert address["endpoint"] in [s[0] for s in sent] and "12,345" in sent[0][1] and f"/claims/{code}" in sent[0][1]

    def gone(*_, **__):
        from types import SimpleNamespace
        raise push.WebPushException("gone", response=SimpleNamespace(status_code=410, text="", headers={}))
    monkeypatch.setattr(push, "webpush", gone)
    with session_scope() as s:
        push.deliver(s, s.get(Notification, note.id))
    with session_scope() as s:
        assert s.scalar(select(PushSubscription).where(PushSubscription.endpoint == address["endpoint"])) is None


def test_lists_and_search_for_the_officer(officer):
    person = Farmer(name="Findme Singh")
    code = person.claim()["code"]
    assert [c["code"] for c in officer.get("/claims?q=findme")["claims"]] == [code]
    assert officer.get("/claims?q=%25")["claims"] == []                                            # % is just a character
    products = officer.get("/overview")["products"]
    assert [p["code"] for p in products] == ["FLOOD-SHIELD", "SEASON-COVER", "TOTAL-CARE"]
    rows = officer.get("/products/FLOOD-SHIELD")["policies"]
    assert any(r["farmer"]["name"] == "Findme Singh" and r["open_claims"] == 1 for r in rows)
    page = officer.get(f"/farmers/{person.get('/me')['farmer']['code']}")
    assert page["claims"][0]["code"] == code
    system = officer.get("/system")
    assert system["chain"]["state"] == "ready" and system["model"] == {"state": "ready", "infrared": True, "colour": True}


def test_unsent_uploads_are_tidied_away(farmer, db):
    import datetime as dt

    from app.models import ClaimFile
    old, fresh = farmer.upload(), farmer.upload()
    db.get(ClaimFile, uuid.UUID(old["id"])).created_at -= dt.timedelta(days=40)
    db.get(ClaimFile, uuid.UUID(fresh["id"])).created_at -= dt.timedelta(days=20)                 # a farmer may need a while to finish a claim
    db.commit()
    image = farmer.upload(aerial(), "aerial", image_type="colour")
    scan = farmer.post(f"/files/{image['id']}/scan", 202, json={})["id"]
    run_scans()
    folder = store.root() / store.scan_dir(scan)
    assert folder.is_dir()
    farmer.call("DELETE", f"/files/{image['id']}", 204)
    assert not folder.exists()
    worker.tidy()
    farmer.get(f"/files/{old['id']}/preview", 404)
    farmer.get(f"/files/{fresh['id']}/preview")


def test_correcting_a_claim_to_which_the_officer_added_an_image(farmer, officer):
    code = farmer.claim()["code"]
    officer.post(f"/claims/{code}/aerial", 201, files={"file": ("a.png", aerial(0.6))}, data={"image_type": "colour"})
    run_scans()
    settle()
    officer.post(f"/claims/{code}/reject", json={"reason_type": "form_error", "reason_text": "Please correct the date"})
    settle()
    old = farmer.get(f"/claims/{code}")
    assert error(Farmer().claim(422, files=[f["id"] for f in old["files"]]))["code"] == "file_missing"
    new = farmer.claim(previous_code=code, damage_at=days_back(4), files=[f["id"] for f in old["files"]])
    assert len(new["files"]) == 2 and new["damage_percent"] == old["damage_percent"] > 59
    settle()
    assert farmer.get(f"/claims/{new['code']}/verify")["state"] == "matches"
    officer.post(f"/claims/{new['code']}/aerial", 201, files={"file": ("a.png", aerial(0.2))}, data={"image_type": "colour"})
    run_scans()
    settle()
    assert farmer.get(f"/claims/{new['code']}")["damage_percent"] < 21 and farmer.get(f"/claims/{new['code']}/verify")["state"] == "matches"


def test_flooded_area_when_the_ground_resolution_is_known(farmer, officer):
    image = farmer.upload(aerial(0.5, 600), "aerial", image_type="colour")
    code = farmer.claim(files=[farmer.upload()["id"], image["id"]])["code"]
    run_scans()
    settle()
    assert "flood_area_hectares" not in officer.get(f"/claims/{code}")["scans"][0]                 # never made up
    officer.post(f"/claims/{code}/scan", 422, json={"file_id": image["id"], "ground_cm": 0})
    officer.post(f"/claims/{code}/scan", 202, json={"file_id": image["id"], "ground_cm": 10})
    run_scans()
    settle()
    scan = officer.get(f"/claims/{code}")["scans"][0]
    assert abs(scan["flood_area_hectares"] - 0.18) < 0.01                                          # 60 m x 60 m, half of it
    assert officer.get(f"/claims/{code}/verify")["state"] == "matches"


def test_the_last_page_of_the_list_is_never_empty(officer):
    Farmer().claim()
    answer = officer.get("/claims?page=500")
    assert answer["claims"] and answer["page"] == answer["pages"]
