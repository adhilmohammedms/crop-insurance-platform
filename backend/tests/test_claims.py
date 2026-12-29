import datetime as dt
import io
import threading
import uuid

import pytest
from app.models import Claim, ClaimFile, Policy
from app.services import files as store
from conftest import Farmer, aerial, claim_row, days_back, error, photo, settle
from PIL import Image
from sqlalchemy import func, select


def test_claim_waits_until_the_chain_confirms_it(farmer, db):
    claim = farmer.claim()
    assert claim["code"].startswith("CLM-") and claim["status"] == "pending"
    assert claim["chain_state"] == "waiting" and claim["chain"]["tx"] is None
    settle()
    claim = farmer.get(f"/claims/{claim['code']}")
    assert claim["chain_state"] == "recorded" and claim["chain"]["tx"].startswith("0x")
    assert farmer.get("/claims")["claims"][0]["code"] == claim["code"]


@pytest.mark.parametrize("change, code", [
    ({"damage_at": days_back(-1)}, "future_date"), ({"damage_at": days_back(100)}, "outside_cover"),
    ({"cause": "meteor"}, "unknown_cause"), ({"crop": "tulips"}, "unknown_crop"), ({"policy_id": str(uuid.uuid4())}, "unknown_policy"),
    ({"files": []}, "photo_needed"), ({"files": [str(uuid.uuid4())]}, "file_missing"), ({"description": "short"}, "check_form"),
])
def test_wrong_claims_are_refused_with_a_reason(farmer, change, code):
    answer = error(farmer.claim(422, **change))
    assert answer["code"] == code and answer["message"]


def test_expired_policy(farmer, db):
    policy = db.get(Policy, uuid.UUID(farmer.policy["id"]))
    today = dt.date.today()
    policy.start_date, policy.end_date = today - dt.timedelta(days=200), today - dt.timedelta(days=20)
    db.commit()
    assert error(farmer.claim(422))["code"] == "outside_cover"                       # damage after the end
    assert farmer.claim(damage_at=days_back(25))["status"] == "pending"              # damage before it, sent in time
    policy.end_date = today - dt.timedelta(days=40)
    db.commit()
    assert error(farmer.claim(422, damage_at=days_back(45)))["code"] == "policy_expired"


def test_double_click_makes_one_claim(farmer, db):
    form = farmer.claim_form()
    answers = []
    threads = [threading.Thread(target=lambda: answers.append(farmer.post("/claims", None, json=form))) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert all("code" in a for a in answers), answers
    assert {a.get("code") for a in answers} == {answers[0]["code"]} and answers[0]["code"].startswith("CLM-")
    assert db.scalar(select(func.count()).select_from(Claim).where(Claim.idempotency_key == uuid.UUID(form["key"]))) == 1


def test_same_field_and_day_only_once_even_at_the_same_moment(farmer):
    forms = [farmer.claim_form() for _ in range(4)]
    answers = []
    threads = [threading.Thread(target=lambda f=f: answers.append(farmer.post("/claims", None, json=f))) for f in forms]
    [t.start() for t in threads]
    [t.join() for t in threads]
    good = [a for a in answers if "code" in a]
    assert len(good) == 1
    assert {a["error"]["code"] for a in answers if "error" in a} == {"duplicate_claim"}
    assert all(a["error"]["claim"] == good[0]["code"] for a in answers if "error" in a)
    farmer.claim(damage_at=days_back(5))                                             # another day is fine


def test_the_day_is_the_indian_day(farmer, db):
    day = dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=3)
    late_evening_utc = dt.datetime.combine(day, dt.time(20, 0), dt.timezone.utc)     # already the next day in India
    code = farmer.claim(damage_at=late_evening_utc.isoformat())["code"]
    assert claim_row(db, code).damage_date == day + dt.timedelta(days=1)


def test_farmers_cannot_reach_each_others_data(farmer):
    claim = farmer.claim()
    stranger = Farmer()
    file = claim["files"][0]["id"]
    for path in (f"/claims/{claim['code']}", f"/claims/{claim['code']}/verify", f"/files/{file}/preview", f"/files/{file}/original"):
        farmer.get(path, None)
        assert error(stranger.get(path, 404))["code"] == "not_found"
    assert stranger.get("/claims")["claims"] == []
    assert error(stranger.claim(422, files=[file]))["code"] == "file_missing"
    assert error(stranger.claim(422, policy_id=farmer.policy["id"]))["code"] == "unknown_policy"
    stranger.call("DELETE", f"/files/{file}", 204)                                   # silently does nothing
    farmer.get(f"/files/{file}/preview")


def test_checks_point_out_problems(farmer, officer):
    exif = Image.Exif()
    exif[0x8769] = {0x9003: "2020:01:01 10:00:00"}
    exif[0x8825] = {1: "N", 2: (10.0, 0.0, 0.0), 3: "E", 4: (77.0, 0.0, 0.0)}
    old = farmer.upload(photo(exif=exif))
    code = farmer.claim(files=[old["id"]], cause="fire", crop="maize", damage_at=days_back(20))["code"]
    checks = {c["code"]: c["status"] for c in officer.get(f"/claims/{code}")["checks"]}
    assert checks == {"in_cover": "ok", "cause": "warning", "crop": "warning", "late": "warning", "photo_date": "warning",
                      "photo_place": "warning", "reused": "ok"}


def test_same_photo_in_two_claims_is_noticed(farmer, officer):
    data = photo()
    first = farmer.claim(files=[farmer.upload(data)["id"]])["code"]
    other = Farmer()
    second = other.claim(files=[other.upload(data)["id"]])["code"]
    check = next(c for c in officer.get(f"/claims/{second}")["checks"] if c["code"] == "reused")
    assert check["status"] == "warning" and first in check["detail"]


# ---------------------------------------------------------------- uploads

def cut_off(data: bytes) -> bytes:
    return data[: len(data) // 2]


@pytest.mark.parametrize("data, status, code", [
    (b"", 422, "empty_file"), (b"this is text, not a picture", 422, "unreadable_image"), (cut_off(photo()), 422, "unreadable_image"),
    (cut_off(photo(fmt="PNG")), 422, "unreadable_image"), (b"%PDF-1.7 ...", 422, "unreadable_image"), (photo(fmt="GIF"), 422, "wrong_file_type"),
    (photo(size=(20, 20)), 422, "image_too_small"), (b"\xff\xd8" + b"0" * (2 * 1024 * 1024 + 5), 413, "file_too_large"),
], ids=["empty", "text", "cut-jpg", "cut-png", "pdf", "gif", "tiny", "huge"])
def test_bad_files_are_refused_and_leave_nothing_behind(farmer, data, status, code):
    before = sorted(p for p in store.root().rglob("*") if p.is_file())
    assert error(farmer.upload(data, expect=status))["code"] == code
    assert sorted(p for p in store.root().rglob("*") if p.is_file()) == before


def test_too_many_pixels(farmer):
    big = io.BytesIO()
    Image.new("1", (12_000, 12_000)).save(big, "PNG")                                # small file, 144 megapixels
    assert error(farmer.upload(big.getvalue(), expect=422))["code"] == "image_too_large"


def test_aerial_rules(farmer):
    grey = io.BytesIO()
    Image.new("L", (600, 600), 90).save(grey, "PNG")
    assert error(farmer.upload(grey.getvalue(), "aerial", 422, image_type="colour"))["code"] == "wrong_aerial_image"
    assert error(farmer.upload(aerial(), "aerial", 422))["code"] == "image_type_needed"
    farmer.upload(aerial(), "aerial", image_type="infrared")


def test_previews_do_not_reveal_the_location_and_originals_are_untouched(farmer, db):
    exif = Image.Exif()
    exif[0x8825] = {1: "N", 2: (12.0, 30.0, 0.0), 3: "E", 4: (76.0, 30.0, 0.0)}
    data = photo(exif=exif)
    file = farmer.upload(data)
    assert file["has_location"] and "latitude" not in file
    assert not Image.open(io.BytesIO(farmer.get(f"/files/{file['id']}/preview").content)).getexif()
    original = farmer.get(f"/files/{file['id']}/original")
    assert original.content == data and "attachment" in original.headers["content-disposition"]
    row = db.get(ClaimFile, uuid.UUID(file["id"]))
    assert (row.latitude, row.longitude) == (12.5, 76.5)


def test_a_retried_upload_is_stored_once(farmer, db):
    key, data = str(uuid.uuid4()), photo()
    ids = []
    threads = [threading.Thread(target=lambda: ids.append(farmer.upload(data, client_key=key)["id"])) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(set(ids)) == 1 == db.scalar(select(func.count()).select_from(ClaimFile).where(ClaimFile.client_key == uuid.UUID(key)))
    farmer.call("DELETE", f"/files/{ids[0]}", 204)
    farmer.get(f"/files/{ids[0]}/preview", 404)


def test_sent_photos_cannot_be_removed(farmer):
    claim = farmer.claim()
    assert error(farmer.call("DELETE", f"/files/{claim['files'][0]['id']}", 409))["code"] == "file_in_claim"
