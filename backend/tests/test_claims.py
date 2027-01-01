import datetime as dt
import io
import threading
import uuid
from pathlib import Path

import numpy as np
import pytest
from app.config import get_settings
from app.main import app
from app.models import Claim, ClaimFile, Policy
from app.services import files as store
from conftest import HEADERS, ROOT, Farmer, aerial, claim_row, days_back, error, photo, settle
from fastapi.testclient import TestClient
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
    for size in ((12_000, 12_000), (7_000, 6_000)):                                  # small files: 144 megapixels, and 42 that are not a JPG
        big = io.BytesIO()
        Image.new("1", size).save(big, "PNG")
        assert error(farmer.upload(big.getvalue(), expect=422))["code"] == "image_too_large"


def test_a_repeated_send_with_other_content_is_not_swallowed(farmer):
    """The first answer got lost, the farmer corrects something and sends again."""
    form = farmer.claim_form()
    code = farmer.post("/claims", 201, json=form)["code"]
    assert farmer.post("/claims", 201, json=form)["code"] == code                    # exactly the same: fine
    for change in ({"description": "Only a corner of the field is under water."}, {"damage_at": days_back(3)}, {"crop": "maize"},
                   {"files": [*form["files"], farmer.upload()["id"]]}):
        answer = error(farmer.post("/claims", 409, json={**form, **change}))
        assert answer["code"] == "already_sent" and answer["claim"] == code


def test_a_missing_picture_is_named(farmer):
    kept, gone = farmer.upload()["id"], farmer.upload()["id"]
    farmer.call("DELETE", f"/files/{gone}", 204)
    answer = error(farmer.claim(422, files=[kept, gone]))
    assert answer["code"] == "file_missing" and answer["missing"] == [gone]


def test_somebody_else_logged_in_on_the_same_phone(farmer):
    """The app says for whom it sends. Another farmer's login must not be used for it."""
    other = Farmer()
    me = other.get("/me")["farmer"]["id"]
    farmer.http.headers["x-crop-farmer"] = me
    for call in (lambda: farmer.claim(401, files=[str(uuid.uuid4())]), lambda: farmer.upload(expect=401), lambda: farmer.get("/home", 401)):
        assert error(call())["code"] == "other_account"
    farmer.http.headers["x-crop-farmer"] = farmer.http.get("/api/farmer/me", headers={"x-crop-farmer": ""}).json()["farmer"]["id"]
    assert farmer.http.get("/api/farmer/home").headers["cache-control"] == "no-store"


def test_damage_on_the_day_but_before_the_policy(officer):
    person = Farmer(days_ago=0)
    now = dt.datetime.now(dt.timezone.utc)
    midnight = dt.datetime.combine(now.astimezone(store.IST).date(), dt.time.min, store.IST)
    code = person.claim(damage_at=midnight.isoformat())["code"]
    checks = {c["code"]: c["status"] for c in officer.get(f"/claims/{code}")["checks"]}
    assert checks["before_policy"] == "warning" and "in_cover" not in checks


@pytest.mark.parametrize("change", [{"damage_at": "0001-01-01T00:00:00+14:00"}, {"damage_at": "9999-12-31T23:59:59-12:00"}])
def test_impossible_dates_get_a_normal_answer(farmer, change):
    assert error(farmer.claim(422, **change))["field"] == "damage_at"


def test_invisible_characters(farmer, officer):
    claim = farmer.claim(description="Water\x00 stands\x07 in the field.\r\nSince Monday.")
    assert claim["description"] == "Water stands in the field.\nSince Monday."
    for answer in (farmer.get("/claims/CLM%00", 422), officer.get("/claims?q=%00", 422)):
        assert error(answer)["code"] == "check_form"
    officer.post("/login", 422, json={"officer_id": "OFF\x00", "password": "x"})


def test_aerial_rules(farmer):
    grey = io.BytesIO()
    Image.new("L", (600, 600), 90).save(grey, "PNG")
    assert error(farmer.upload(grey.getvalue(), "aerial", 422, image_type="colour"))["code"] == "wrong_aerial_image"
    assert error(farmer.upload(aerial(), "aerial", 422))["code"] == "image_type_needed"
    farmer.upload(aerial(), "aerial", image_type="infrared")
    exif = Image.Exif()
    exif[0x010F] = "samsung"
    assert error(farmer.upload(photo(exif=exif), "aerial", 422, image_type="colour"))["code"] == "phone_photo"      # never measured
    farmer.upload(photo(exif=exif))
    sideways = Image.Exif()
    sideways[0x0112] = 6
    turned = farmer.upload(photo(size=(640, 480), exif=sideways))
    assert (turned["width"], turned["height"]) == (480, 640)


@pytest.mark.parametrize("mode, fmt", [("RGB", "PNG"), ("RGBA", "PNG"), ("RGBA", "TIFF"), ("P", "PNG"), ("L", "PNG"), ("LA", "PNG"), ("I;16", "PNG"), ("CMYK", "TIFF"), ("RGB", "WEBP")])
def test_previews_of_every_kind_of_picture(farmer, monkeypatch, mode, fmt):
    """Large pictures are shrunk in bands to save memory. The preview must still look the same."""
    x = np.linspace(20, 235, 4000).astype(np.uint8)
    picture = Image.fromarray(np.broadcast_to(x, (3400, 4000)).copy())
    data = io.BytesIO()
    if mode == "I;16":
        picture = Image.fromarray((np.broadcast_to(x, (3400, 4000)).astype(np.uint16) * 256))
    else:
        picture = picture.convert("RGB").convert(mode) if mode != "L" else picture
    picture.save(data, fmt, **({"compression": "tiff_lzw"} if fmt == "TIFF" else {}))
    monkeypatch.setattr(get_settings(), "max_photo_mb", 60)
    monkeypatch.setattr(get_settings(), "max_aerial_mb", 60)
    file = farmer.upload(data.getvalue())
    shown = np.asarray(Image.open(io.BytesIO(farmer.get(f"/files/{file['id']}/preview").content)).convert("L")).astype(int)
    assert shown.shape == (1360, 1600)
    if mode not in ("I;16", "CMYK"):
        assert abs(shown[700, ::100] - np.linspace(20, 235, 1600)[::100]).max() <= 6
        assert np.ptp(shown[:, 800]) <= 6                                            # no visible seams between the bands


def test_the_type_check_is_the_same_in_both_services(farmer):
    here = Path(store.__file__).with_name("image_type.py").read_text(encoding="utf-8")
    assert here == (ROOT / "model-service" / "engine" / "image_type.py").read_text(encoding="utf-8")
    rng = np.random.default_rng(3)
    base, other = (rng.random((64, 64)).repeat(8, 0).repeat(8, 1) for _ in range(2))
    noise = lambda: rng.random((512, 512)) * 0.1  # noqa: E731
    data = io.BytesIO()
    Image.fromarray((np.dstack([other + noise(), base + noise(), base + noise()]) / 1.1 * 255).astype(np.uint8)).save(data, "PNG")
    assert farmer.upload(data.getvalue(), "aerial", image_type="colour")["wrong_type"] is True          # known at once, before any flood check
    assert farmer.upload(data.getvalue(), "aerial", image_type="infrared")["wrong_type"] is False


def test_uploads_are_limited_before_anything_is_stored(farmer, monkeypatch):
    visitor = Farmer.__new__(Farmer)
    visitor.area, visitor.http = "farmer", TestClient(app, headers=HEADERS)
    assert error(visitor.upload(photo(), expect=401))["code"] == "login_needed"

    def endless(size):                                                               # no announced length
        yield b"--b\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.jpg\"\r\n\r\n"
        for _ in range(size // 65536):
            yield b"0" * 65536
    kind = {"content-type": "multipart/form-data; boundary=b"}
    assert error(farmer.post("/files", 413, content=endless(8 * 1024 * 1024), headers=kind))["code"] == "file_too_large"
    assert error(farmer.post("/claims", 413, content=endless(512 * 1024)))["code"] == "file_too_large"
    farmer.upload()
    with monkeypatch.context() as m:
        m.setattr(get_settings(), "max_open_upload_mb", 0)
        assert error(farmer.upload(expect=429))["code"] == "too_many_files"
        m.setattr(get_settings(), "max_open_upload_mb", 400)
        m.setattr(get_settings(), "min_free_disk_mb", 10**9)
        assert error(farmer.upload(expect=503))["code"] == "storage_full"


@pytest.mark.parametrize("before", ['theme={"a":1}', "flag", "path=/x"])
def test_unusual_cookies_of_other_programs_do_not_stop_an_upload(farmer, before):
    """On localhost all ports share their cookies."""
    own = "; ".join(f"{name}={value}" for name, value in farmer.http.cookies.items())
    assert own
    fresh = TestClient(app, headers={**HEADERS, "cookie": f"{before}; {own}"})
    answer = fresh.post("/api/farmer/files", data={"kind": "photo", "client_key": str(uuid.uuid4())}, files={"file": ("p.jpg", photo())})
    assert answer.status_code == 201, answer.text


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
