"""
The tests use the real parts: PostgreSQL, a blockchain node (Hardhat) with our contracts, and the model
server with the stand-in model. Every test run gets its own database and its own ports, so several runs
can work side by side.

Needed: a PostgreSQL server (TEST_POSTGRES_URL) and `npm install` done in ../blockchain.
"""
import atexit
import datetime as dt
import io
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import httpx
import numpy as np
import psycopg
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
WORK = Path(tempfile.mkdtemp(prefix="crop-tests-"))
sys.path.insert(0, str(ROOT / "backend"))
POSTGRES = os.environ.get("TEST_POSTGRES_URL", "postgresql://test:test@127.0.0.1:55432/test")
DB = "t_" + secrets.token_hex(5)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


CHAIN_PORT, MODEL_PORT = free_port(), free_port()
os.environ.update(
    CROP_MIN_FREE_DISK_MB="50",
    CROP_DATABASE_URL=POSTGRES.replace("postgresql://", "postgresql+psycopg://").rsplit("/", 1)[0] + "/" + DB,
    CROP_SECRETS_DIR=str(WORK / "secrets"), CROP_API_SECRETS_DIR=str(WORK / "api-secrets"), CROP_DB_SECRET_DIR=str(WORK / "dbs"), CROP_CHAIN_CONFIG_DIR=str(WORK / "chain"),
    CROP_FILES_DIR=str(WORK / "files"), CROP_CHAIN_RPC_URL=f"http://127.0.0.1:{CHAIN_PORT}", CROP_MODEL_URL=f"http://127.0.0.1:{MODEL_PORT}",
    CROP_MAX_PHOTO_MB="2", CROP_MAX_AERIAL_MB="4", CROP_REGISTER_MAX_PER_HOUR="1000", CROP_LOGIN_MAX_FAILURES_ADDRESS="1000",
)


def sql(statement: str, url: str = POSTGRES) -> None:
    with psycopg.connect(url, autocommit=True) as c:
        c.execute(statement)


def start_services() -> None:
    quiet = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    from app import bootstrap
    bootstrap.main()
    sql(f'create database "{DB}"')
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT / "backend", check=True, **quiet)
    subprocess.run([sys.executable, str(ROOT / "model-service" / "make_test_model.py"), str(WORK / "models")], check=True, **quiet)
    node = shutil.which("node")
    hardhat = ROOT / "blockchain" / "node_modules" / "hardhat" / "internal" / "cli" / "bootstrap.js"
    chain = subprocess.Popen([node, str(hardhat), "node", "--port", str(CHAIN_PORT)], cwd=ROOT / "blockchain", **quiet)
    model = subprocess.Popen([sys.executable, "-m", "uvicorn", "server:app", "--port", str(MODEL_PORT)], cwd=ROOT / "model-service", **quiet,
                             env={**os.environ, "CROP_MODELS_DIR": str(WORK / "models"), "SCAN_DEVICE": "cpu", "SCAN_THREADS": "2"})

    def stop():
        for process in (chain, model):
            process.kill()
            process.wait()
        from app.db import engine
        engine().dispose()
        sql(f'drop database if exists "{DB}" with (force)')
        shutil.rmtree(WORK, ignore_errors=True)
    atexit.register(stop)

    deadline = time.time() + 60
    for url, send in ((f"http://127.0.0.1:{MODEL_PORT}/health", httpx.get),
                      (f"http://127.0.0.1:{CHAIN_PORT}", lambda u: httpx.post(u, json={"jsonrpc": "2.0", "id": 1, "method": "eth_chainId", "params": []}))):
        while True:
            try:
                assert send(url).status_code == 200
                break
            except (httpx.HTTPError, AssertionError):
                assert time.time() < deadline, f"{url} did not start"
                time.sleep(0.2)


start_services()

from app import seed_data, worker  # noqa: E402
from app.db import factory, session_scope  # noqa: E402
from app.main import app  # noqa: E402
from app.models import ChainJob, Claim, User  # noqa: E402
from app.security import hash_password  # noqa: E402
from app.services import verify  # noqa: E402
from app.services.chain import get_chain  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import func, select, text, update  # noqa: E402

verify.LOOK_AGAIN = 0.01
HEADERS = {"x-crop-app": "1"}
PASSWORD = "field-water-sun"  # check-secrets: allow (exists only during a test run)
_phone = iter(range(5550100000, 5559999999))
_fast = hash_password(PASSWORD)

with session_scope() as _db:
    seed_data.add_products(_db)
    get_chain().deploy(_db)


# ---------------------------------------------------------------- helpers

def settle(limit: int = 60) -> None:
    """Do all waiting blockchain work now."""
    for _ in range(limit):
        with session_scope() as db:
            db.execute(update(ChainJob).where(ChainJob.state == "waiting").values(next_try_at=dt.datetime.now(dt.timezone.utc)))
            db.commit()
            job = worker.next_chain_job(db)
            if job is None:
                return
            worker.run_chain_job(db, job)
    raise AssertionError("the blockchain work did not finish")


def run_scans() -> None:
    while True:
        with session_scope() as db:
            scan = worker.take_scan(db)
        if scan is None:
            return
        worker.run_scan(scan)


def photo(colour=(90, 130, 70), size=(640, 480), exif=None, fmt="JPEG") -> bytes:
    noise = np.random.default_rng(secrets.randbits(32)).integers(-20, 20, (size[1], size[0], 3))
    image = Image.fromarray(np.clip(np.array(colour) + noise, 0, 255).astype(np.uint8))
    out = io.BytesIO()
    image.save(out, fmt, **({"exif": exif} if exif else {}))
    return out.getvalue()


def aerial(flood=0.4, size=600) -> bytes:
    """Colours the stand-in model understands: blue = flood, green = crop."""
    a = np.empty((size, size, 3), np.uint8)
    a[:] = (60, 150, 60)
    a[:, : round(size * flood)] = (40, 60, 200)
    a[0, 0, 2] = secrets.randbelow(255)          # every image is different
    out = io.BytesIO()
    Image.fromarray(a).save(out, "PNG")
    return out.getvalue()


class Person:
    def __init__(self, area: str):
        self.area, self.http = area, TestClient(app, headers=HEADERS)

    def call(self, method: str, path: str, expect: int | None = 200, **kwargs):
        response = self.http.request(method, f"/api/{self.area}{path}", **kwargs)
        if expect is not None:
            assert response.status_code == expect, f"{method} {path}: {response.status_code} {response.text[:300]}"
        return response.json() if response.content and "json" in response.headers.get("content-type", "") else response

    def get(self, path, expect=200, **k):
        return self.call("GET", path, expect, **k)

    def post(self, path, expect=200, **k):
        return self.call("POST", path, expect, **k)


def register_form(**over) -> dict:
    form = {
        "name": "Test Farmer", "phone": str(next(_phone)), "password": PASSWORD, "village": "Testpur", "district": "Testnad", "state": "Karnataka",
        "account_name": "Test Farmer", "account_number": "9" + f"{secrets.randbelow(10**11):011d}", "bank_code": "DEMO0123456",
        "plot": {"name": "River field", "survey_number": "12/3", "crop": "paddy", "area_hectares": 2.0, "latitude": 12.5, "longitude": 76.5},
        "product_code": "FLOOD-SHIELD"}
    form.update(over)
    return form


class Farmer(Person):
    def __init__(self, days_ago: int = 60, **over):
        super().__init__("farmer")
        self.form = register_form(**over)
        self.post("/register", 201, json=self.form)
        self.policy = self.get("/home")["policies"][0]
        if days_ago:                 # a policy that already runs for a while
            from app.models import Policy
            with session_scope() as db:
                p = db.get(Policy, uuid.UUID(self.policy["id"]))
                p.start_date -= dt.timedelta(days=days_ago)
                p.end_date -= dt.timedelta(days=days_ago)
            self.policy = self.get("/home")["policies"][0]

    def upload(self, data: bytes | None = None, kind="photo", expect=201, name="photo.jpg", **fields):
        return self.post("/files", expect, files={"file": (name, data if data is not None else photo())}, data={"kind": kind, **fields})

    def claim_form(self, **over) -> dict:
        form = {"key": str(uuid.uuid4()), "policy_id": self.policy["id"], "crop": "paddy", "cause": "flood", "damage_at": days_back(2),
                "description": "The river came over the bank and the field is under water."}
        form.update(over)
        if "files" not in form:
            form["files"] = [self.upload()["id"]]
        return form

    def claim(self, expect=201, **over):
        return self.post("/claims", expect, json=self.claim_form(**over))


def days_back(days: float) -> str:
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).isoformat()


def error(response) -> dict:
    return response["error"]


@pytest.fixture
def farmer() -> Farmer:
    return Farmer()


class Officer(Person):
    def post(self, path, expect=200, **k):
        """Like the portal, a decision says which version of the evidence was on the screen."""
        if path.endswith(("/approve", "/reject")) and "json" in k and "seen" not in k["json"]:
            k["json"] = {**k["json"], "seen": self.get(path.rsplit("/", 1)[0])["evidence_version"]}
        return super().post(path, expect, **k)


def make_officer(name="Test Officer") -> Person:
    login = "OFF-" + secrets.token_hex(4).upper()
    with session_scope() as db:
        db.add(User(role="officer", login=login, name=name, password_hash=_fast))
    person = Officer("officer")
    person.login = login
    person.post("/login", json={"officer_id": login, "password": PASSWORD})
    return person


@pytest.fixture
def officer() -> Person:
    return make_officer()


@pytest.fixture
def db():
    with factory()() as session:
        yield session


def claim_row(db, code: str) -> Claim:
    db.expire_all()
    return db.scalar(select(Claim).where(Claim.code == code))


@pytest.fixture
def chain_down(monkeypatch):
    """Points the app at a port where nothing is listening. Call the returned function to bring it back."""
    provider = get_chain().w3.provider
    real = provider.endpoint_uri
    provider.endpoint_uri = "http://127.0.0.1:9"
    yield lambda: setattr(provider, "endpoint_uri", real)
    provider.endpoint_uri = real


__all__ = ["json"]


# ---------------------------------------------------------------- for the payment tests

def recorded(farmer, **over) -> str:
    code = farmer.claim(**over)["code"]
    settle()
    return code


def wallet(db, code) -> str:
    return claim_row(db, code).farmer.wallet


def job_for(s, code, kind) -> ChainJob:
    s.execute(update(ChainJob).values(next_try_at=func.now()))
    job = worker.next_chain_job(s)
    assert job.kind == kind
    return job


def edit(db, statement, **values):
    db.execute(text(statement), values)
    db.commit()
