"""
Fictional people and claims, so both portals have something to show: python -m app.demo

It runs once, after the first start. Everything goes through the same steps as real use: the pictures
are uploaded, the flood model scans them, the claims are written on the blockchain and the officer's
decisions pay test rupees. If it is interrupted, running it again continues where it stopped.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import sys
import time
import uuid

from sqlalchemy import select

from . import demo_images as draw
from .catalog import RUPEE
from .config import IST, get_settings
from .db import session_scope
from .models import AuditEntry, Claim, ClaimFile, Farmer, Plot, Product, Scan, User
from .routers.farmer import create_farmer
from .security import hash_password, now
from .services import claims as rules
from .services.files import store_upload

SPACE = uuid.UUID("5f0c1c1e-0000-4000-8000-000000000001")
OFFICER = ("OFF-001", "Kavya Demo")

# made-up people; phone numbers starting with 555 do not exist in India
FARMERS = [
    dict(phone="5550001001", name="Ravi Demogowda", village="Nadipura", district="Kaveri", state="Karnataka", plots=[
        ("River field", "41/2", "paddy", 240, 12.5218, 76.8951, "FLOOD-SHIELD", 70), ("Upper field", "41/5", "sugarcane", 120, 12.5243, 76.8978, "TOTAL-CARE", 70)]),
    dict(phone="5550001002", name="Lakshmi Samplekar", village="Hosahalli", district="Kaveri", state="Karnataka", plots=[
        ("Temple side", "17/1", "maize", 180, 12.6011, 76.9502, "FLOOD-SHIELD", 55)]),
    dict(phone="5550001003", name="Iqbal Testwala", village="Raniganj", district="Doab", state="Uttar Pradesh", plots=[
        ("Long strip", "203", "wheat", 310, 26.4499, 80.3319, "SEASON-COVER", 45)]),
    dict(phone="5550001004", name="Mary Fieldsworth", village="Kadalur", district="Backwater", state="Kerala", plots=[
        ("Coconut corner", "8/3", "banana", 90, 9.4981, 76.3388, "FLOOD-SHIELD", 80)]),
    dict(phone="5550001005", name="Suresh Exampleton", village="Ponnur", district="Delta", state="Andhra Pradesh", plots=[
        ("Canal field", "112/4", "paddy", 200, 16.0675, 80.5530, "SEASON-COVER", 40)]),
    dict(phone="5550001006", name="Gita Mockwani", village="Shantipur", district="Ganga", state="West Bengal", plots=[
        ("House field", "56", "vegetables", 75, 23.2505, 88.4344, "TOTAL-CARE", 100), ("Far field", "59/1", "paddy", 160, 23.2551, 88.4402, "FLOOD-SHIELD", 60)]),
]

# farmer, plot, days since the damage, cause, number of photos, aerial image (type, flooded share, drawing number), text, decision
CLAIMS = [
    dict(key="a", farmer=0, plot=0, days=12, cause="flood", photos=2, aerial=("infrared", 0.42, 34),
         text="The river came over the bank at night. About half of the field was under water for four days and the plants there are rotting.",
         decide=("approve", 62_500 * RUPEE)),
    dict(key="b", farmer=1, plot=0, days=3, cause="flood", photos=2, aerial=("colour", 0.62, 51),
         text="After two days of heavy rain the lower part of the field is still under water. The maize there has turned yellow."),
    dict(key="c", farmer=2, plot=0, days=9, cause="drought", photos=2, aerial=None,
         text="There was no rain for seven weeks and the canal is dry. The soil has deep cracks and most of the wheat has dried up."),
    dict(key="d", farmer=3, plot=0, days=15, cause="storm", photos=1, aerial=None,
         text="Strong wind broke many banana plants. The rest are leaning and will not carry fruit.",
         decide=("reject", "not_covered", "Flood Shield covers flood damage only. Wind damage is not part of this policy. Season Cover or Total Crop Care would cover it.")),
    dict(key="e", farmer=4, plot=0, days=2, cause="flood", photos=2, aerial=None,
         text="The canal broke and water ran into the field. I do not have a picture from above."),
    dict(key="f", farmer=5, plot=0, days=20, cause="pest", photos=2, aerial=None,
         text="Insects have eaten the leaves of nearly all plants. Spraying twice did not help.", decide=("approve", 18_000 * RUPEE)),
    dict(key="g", farmer=5, plot=1, days=6, cause="flood", photos=1, aerial=("infrared", 0.28, 41), wrong_crop="wheat",
         text="Water from the pond ran over into the field.",
         decide=("reject", "form_error", "The form says wheat, but the photo and your field record show paddy. Please correct the crop and send the claim again."),
         again="Water from the pond ran over into the field. I corrected the crop: it is paddy."),
]


def ident(*parts) -> uuid.UUID:
    return uuid.uuid5(SPACE, "/".join(str(p) for p in parts))


def add_people(passwords: dict) -> None:
    with session_scope() as db:
        if not db.scalar(select(User.id).where(User.role == "officer", User.login == OFFICER[0])):
            db.add(User(role="officer", login=OFFICER[0], name=OFFICER[1], password_hash=hash_password(passwords["officer"]), is_demo=True))
    for index, person in enumerate(FARMERS, 1):
        with session_scope() as db:
            if db.scalar(select(User.id).where(User.role == "farmer", User.login == person["phone"])):
                continue
            farmer = create_farmer(
                db, name=person["name"], phone=person["phone"], password=passwords["farmer"], village=person["village"], district=person["district"],
                state=person["state"], account_name=person["name"], account_number=f"00000000{1000 + index}", bank_code=f"DEMO000000{index}", is_demo=True)
            for name, survey, crop, ares, lat, lon, product, started in person["plots"]:
                plot = rules.add_plot(db, farmer, name=name, survey_number=survey, crop=crop, area_ares=ares, village=person["village"], latitude=lat, longitude=lon)
                rules.take_policy(db, farmer, plot, db.get(Product, product), start=rules.today() - dt.timedelta(days=started))


def upload(db, farmer: Farmer, name: str, kind: str, image_type, data: bytes) -> ClaimFile:
    key = ident("file", name)
    known = db.scalar(select(ClaimFile).where(ClaimFile.client_key == key))
    if known:
        return known
    file = store_upload(io.BytesIO(data), kind, image_type, farmer.user_id, key)
    db.add(file)
    db.commit()
    return file


def send(index: int, item: dict) -> None:
    key = ident("claim", item["key"])
    with session_scope() as db:
        if db.scalar(select(Claim.id).where(Claim.idempotency_key == key)):
            return
        farmer = db.scalar(select(Farmer).where(Farmer.phone == FARMERS[item["farmer"]]["phone"]))
        plot: Plot = farmer.plots[item["plot"]]
        damage = dt.datetime.combine(rules.today() - dt.timedelta(days=item["days"]), dt.time(6 + index, 30), IST)
        taken = min(damage + dt.timedelta(hours=26), dt.datetime.now(IST) - dt.timedelta(hours=1))
        files = [upload(db, farmer, f"{item['key']}-{n}", "photo", None, draw.as_jpeg(
            draw.ground_photo(item["cause"], 10 * index + n + 1), taken + dt.timedelta(minutes=3 * n), (plot.latitude + 0.0004 * n, plot.longitude + 0.0003)))
            for n in range(item["photos"])]
        if item["aerial"]:
            kind, share, seed = item["aerial"]
            aerial = upload(db, farmer, f"{item['key']}-aerial", "aerial", kind,
                            draw.as_jpeg(draw.aerial(kind, share, seed)[0], taken, (plot.latitude, plot.longitude)))
            files.append(aerial)
            if not db.scalar(select(Scan.id).where(Scan.file_id == aerial.id)):
                rules.queue_scan(db, aerial, farmer.user_id, None)
                db.commit()
        from .models import Policy
        policy = db.scalar(select(Policy).where(Policy.plot_id == plot.id))
        claim = rules.submit_claim(db, farmer, key=key, policy_id=policy.id, crop=item.get("wrong_crop", plot.crop), cause=item["cause"],
                                   damage_at=damage, description=item["text"], file_ids=[f.id for f in files], previous_code=None)
        print(f"claim {claim.code} sent ({item['cause']})", flush=True)


def wait_for(what: str, ready, seconds: int = 600) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        with session_scope() as db:
            if ready(db):
                return
        time.sleep(1)
    sys.exit(f"Gave up waiting for {what}. Start it again with: docker compose up -d demo")


def by_key(db, *parts) -> Claim:
    return db.scalar(select(Claim).where(Claim.idempotency_key == ident("claim", *parts)))


def decide(item: dict) -> None:
    kind, *values = item["decide"]
    wait_for("the blockchain", lambda db: by_key(db, item["key"]).chain_state == "recorded")
    wait_for("the flood model", lambda db: rules.active_scan(by_key(db, item["key"])) is None)
    with session_scope() as db:
        claim = by_key(db, item["key"])
        if claim.status == "pending":
            officer = db.scalar(select(User).where(User.role == "officer", User.login == OFFICER[0]))
            if kind == "approve":
                rules.approve(db, officer, claim.code, values[0], None, None)
            else:
                rules.reject(db, officer, claim.code, values[0], values[1], None)
            print(f"claim {claim.code}: {kind}", flush=True)
    wait_for("the payment", lambda db: by_key(db, item["key"]).status in ("approved", "rejected"))


def send_again(item: dict) -> None:
    with session_scope() as db:
        old, key = by_key(db, item["key"]), ident("claim", item["key"], "again")
        if db.scalar(select(Claim.id).where(Claim.idempotency_key == key)):
            return
        claim = rules.submit_claim(db, old.farmer, key=key, policy_id=old.policy_id, crop=old.plot.crop, cause=old.cause, damage_at=old.damage_at,
                                   description=item["again"], file_ids=[f.id for f in old.files], previous_code=old.code)
        print(f"claim {claim.code} sent again after {old.code}", flush=True)


def main() -> None:
    if not get_settings().demo_data:
        return print("demo data is switched off")
    with session_scope() as db:
        if db.scalar(select(AuditEntry.id).where(AuditEntry.action == "demo_loaded")):
            return print("demo data is already there")
    add_people(json.loads(get_settings().secret("demo_passwords.json")))
    for index, item in enumerate(CLAIMS):
        send(index, item)
    for item in CLAIMS:
        if "decide" in item:
            decide(item)
        if "again" in item:
            send_again(item)
    wait_for("the last claim", lambda db: not db.scalar(select(Claim.id).where(Claim.chain_state == "waiting", Claim.submitted_at < now())))
    with session_scope() as db:
        db.add(AuditEntry(action="demo_loaded", details={}))
    print("demo data is ready")


if __name__ == "__main__":
    main()
