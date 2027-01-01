"""
Everything that talks to the private blockchain.

Rules that keep payments safe
  * A transaction is saved in the database before it is sent. After a crash the same signed
    transaction is sent again, which the chain accepts only once.
  * Before anything new is sent, the chain is asked whether the result is already there.
  * One transaction is in flight at a time (one worker, see worker.py).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Optional

import requests
import rlp
from eth_account import Account
from eth_utils import keccak, to_checksum_address
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from web3 import Web3
from web3.exceptions import (
    BlockNotFound, ContractCustomError, ContractLogicError, ContractPanicError, TransactionNotFound, Web3Exception,
)
from web3.middleware import ExtraDataToPOAMiddleware

from ..config import MANUAL_BPS, get_settings
from ..models import ChainDeployment, ChainJob, Claim, Policy

STATES = {0: "none", 1: "pending", 2: "approved", 3: "rejected"}
GAS = 6_000_000
CONTRACTS = ["TestRupee", "PolicyRegistry", "PayoutVault", "ClaimManager"]


class ChainDown(Exception):
    """The blockchain cannot be reached right now. Try again later."""


class ChainMismatch(ChainDown):
    """Blockchain and database do not belong together. Nothing may be written until that is repaired."""


OTHER_CHAIN = ("The blockchain was replaced or emptied: it does not hold the records this database knows about. "
               "Restore the blockchain data that belongs to this database.")
LOST_RECORDS = ("The blockchain lost its newest records, for example in a power cut, or an older copy of it was restored. "
                "The administrator can write them again: see \"Backup and repair\" in the README.")
OLD_DATABASE = ("The blockchain holds more records than this database: the database was replaced or an older copy was restored. "
                "Restore the newest database backup.")


class ChainRefused(Exception):
    """A contract rule was broken. Trying again will not help."""

    def __init__(self, name: str, args: tuple = ()):
        super().__init__(name)
        self.name, self.arguments = name, args


@dataclass
class Sent:
    tx_hash: str
    raw: str


@dataclass
class Receipt:
    ok: bool
    tx_hash: str
    at: dt.datetime


def farmer_wallet(number: int) -> str:
    """
    Each farmer's test-rupee account, derived from one secret that only the worker has. Farmers do not
    need a crypto wallet; the insurer's server looks after the key for them.
    """
    seed = bytes.fromhex(get_settings().chain_keys["farmer_seed"])
    key = hmac.new(seed, f"farmer-{number}".encode(), hashlib.sha256).digest()
    return Account.from_key(key).address


def _connection_problem(exc: BaseException) -> bool:
    return isinstance(exc, (requests.exceptions.RequestException, ConnectionError, TimeoutError))


class Chain:
    def __init__(self, url: str):
        self.w3 = Web3(Web3.HTTPProvider(url, request_kwargs={"timeout": 8}, exception_retry_configuration=None))
        self.w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
        self.build = json.loads(get_settings().contracts_file.read_text(encoding="utf-8"))
        self.keys = get_settings().chain_keys
        self.addresses: dict[str, str] = {}
        self.errors = {
            "0x" + keccak(text=f"{item['name']}({','.join(i['type'] for i in item['inputs'])})")[:4].hex(): item["name"]
            for contract in self.build.values() for item in contract["abi"] if item["type"] == "error"
        }

    # ------------------------------------------------------------ connection

    def guard(self, action):
        """Run a chain call and turn library errors into the two kinds the app understands."""
        try:
            return action()
        except (ContractCustomError, ContractPanicError, ContractLogicError) as exc:
            raise ChainRefused(self.reason(exc)) from exc
        except TransactionNotFound:
            raise
        except Exception as exc:
            if _connection_problem(exc) or isinstance(exc, Web3Exception):
                raise ChainDown(f"{type(exc).__name__}: {exc}"[:280]) from exc
            raise

    def reason(self, exc: Exception) -> str:
        """Name of the contract error. Nodes wrap the error data in different ways, so look for its code."""
        text = f"{getattr(exc, 'data', '')} {exc}"
        for code in re.findall(r"0x[0-9a-fA-F]{8}", text):
            if code.lower() in self.errors:
                return self.errors[code.lower()]
        return next((name for name in self.errors.values() if re.search(rf"\b{name}\(", text)), text.strip()[:120])

    def head(self) -> tuple[int, str]:
        """(latest block number, hash of the very first block)"""
        return self.guard(lambda: (self.w3.eth.block_number, "0x" + bytes(self.w3.eth.get_block(0)["hash"]).hex()))

    def contract(self, name: str):
        return self.w3.eth.contract(address=to_checksum_address(self.addresses[name]), abi=self.build[name]["abi"])

    # ------------------------------------------------------------ sending

    def sign(self, role: str, call=None, data: Optional[str] = None) -> Sent:
        account = Account.from_key(self.keys[role])

        def build() -> Sent:
            tx: dict[str, Any] = {
                "from": account.address, "nonce": self.w3.eth.get_transaction_count(account.address, "latest"),
                "gas": GAS, "gasPrice": 0, "chainId": self.w3.eth.chain_id, "value": 0,
            }
            tx = call.build_transaction(tx) if call is not None else {**tx, "data": data}
            tx.pop("from", None)
            signed = account.sign_transaction(tx)
            return Sent("0x" + bytes(signed.hash).hex(), "0x" + bytes(signed.raw_transaction).hex())

        return self.guard(build)

    def check(self, role: str, call) -> None:
        """Dry run. Raises ChainRefused with the contract's own reason."""
        self.guard(lambda: call.call({"from": Account.from_key(self.keys[role]).address, "gasPrice": 0}))

    def broadcast(self, sent: Sent) -> bool:
        """True if the node has it now. False if the chain moved on and it can never be included."""
        try:
            self.w3.eth.send_raw_transaction(sent.raw)
            return True
        except Exception as exc:
            if _connection_problem(exc):
                raise ChainDown(str(exc)[:280]) from exc
            text = str(exc).lower()
            if "known" in text or "already" in text:
                return True
            if "nonce" in text:
                return False
            raise ChainDown(str(exc)[:280]) from exc

    def receipt(self, tx_hash: str) -> Optional[Receipt]:
        def read() -> Optional[Receipt]:
            try:
                found = self.w3.eth.get_transaction_receipt(tx_hash)
            except TransactionNotFound:
                return None
            stamp = self.w3.eth.get_block(found["blockNumber"])["timestamp"]
            return Receipt(found["status"] == 1, tx_hash, dt.datetime.fromtimestamp(stamp, dt.timezone.utc))
        return self.guard(read)

    def transaction_did(self, tx_hash: Optional[str], contract: str, event: str, code: str) -> bool:
        """Is this really the transaction that recorded this claim?"""
        def read() -> bool:
            try:
                found = self.w3.eth.get_transaction_receipt(tx_hash)
            except (TransactionNotFound, ValueError):
                return False
            kinds = next(e for e in self.build[contract]["abi"] if e.get("name") == event and e["type"] == "event")["inputs"]
            topic = bytes(keccak(text=f"{event}({','.join(i['type'] for i in kinds)})"))
            return any(log["address"].lower() == self.addresses[contract].lower()
                       and [bytes(t) for t in log["topics"][:2]] == [topic, keccak(text=code)] for log in found["logs"])
        return bool(tx_hash) and re.fullmatch(r"0x[0-9a-f]{64}", tx_hash or "") is not None and self.guard(read)

    def find_event(self, contract: str, event: str, key: bytes) -> Optional[Receipt]:
        """The transaction that caused something we find on the chain but have no record of."""
        def read():
            logs = getattr(self.contract(contract).events, event)().get_logs(from_block=0, argument_filters={next(
                i["name"] for i in next(e for e in self.build[contract]["abi"] if e.get("name") == event)["inputs"] if i["indexed"]): key})
            return "0x" + bytes(logs[-1]["transactionHash"]).hex() if logs else None
        tx = self.guard(read)
        return self.receipt(tx) if tx else None

    # ------------------------------------------------------------ deployment

    def deployment_steps(self) -> tuple[dict[str, str], list, list]:
        """
        (addresses, the four contracts, the settings after that). The admin account's first four
        transactions create the contracts, so their addresses are known before they exist.
        """
        admin = Account.from_key(self.keys["admin"]).address
        recorder = Account.from_key(self.keys["recorder"]).address
        decider = Account.from_key(self.keys["decider"]).address

        def address(step: int) -> str:
            return to_checksum_address(keccak(rlp.encode([bytes.fromhex(admin[2:]), step]))[12:])

        names = CONTRACTS
        where = {name: address(i) for i, name in enumerate(names)}
        arguments = {
            "TestRupee": [admin], "PolicyRegistry": [admin], "PayoutVault": [admin, where["TestRupee"]],
            "ClaimManager": [admin, where["PolicyRegistry"], where["PayoutVault"]],
        }

        def deploy(name):
            build = self.build[name]
            return lambda: {"data": self.w3.eth.contract(abi=build["abi"], bytecode=build["bytecode"])
                            .constructor(*arguments[name]).data_in_transaction}

        def role(contract, label, who):
            """Skipped if it is there already, so an interrupted or failed set-up can simply run again."""
            def step():
                functions = self.contract(contract).functions
                if self.guard(lambda: functions.hasRole(keccak(text=label), who).call()):
                    return None
                return {"call": functions.grantRole(keccak(text=label), who)}
            return step

        def opening_balance():
            functions = self.contract("TestRupee").functions
            if self.guard(lambda: functions.totalSupply().call()):
                return None
            return {"call": functions.mint(where["PayoutVault"], get_settings().insurer_opening_balance_rupees * 100)}

        return where, [deploy(name) for name in names], [
            role("PolicyRegistry", "REGISTRAR_ROLE", recorder),
            role("PolicyRegistry", "CLAIMS_ROLE", where["ClaimManager"]),
            role("PayoutVault", "CLAIMS_ROLE", where["ClaimManager"]),
            role("ClaimManager", "RECORDER_ROLE", recorder),
            role("ClaimManager", "DECIDER_ROLE", decider),
            opening_balance,
        ]

    def send_and_wait(self, role: str, *, call=None, data=None, seconds: float = 30) -> Receipt:
        """For set-up work only. Claims and payments go through the saved jobs in worker.py."""
        import time
        sent = self.sign(role, call=call, data=data)
        self.broadcast(sent)
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            done = self.receipt(sent.tx_hash)
            if done:
                if not done.ok:
                    raise ChainRefused("deployment step failed")
                return done
            time.sleep(0.25)
        raise ChainDown("the transaction was not confirmed in time")

    def deploy(self, db: Session) -> None:
        """
        Start-up check, and set-up on a new chain. The contracts are created only for a database that
        has never had any. In every other case the chain must be the one this database belongs to.
        """
        row = db.get(ChainDeployment, 1)
        if row and row.ready:
            return self.check_same(db, row)
        _, genesis = self.head()
        where, contracts, settings = self.deployment_steps()
        self.addresses = where
        admin = Account.from_key(self.keys["admin"]).address
        done = self.guard(lambda: self.w3.eth.get_transaction_count(admin, "latest"))
        if done >= len(contracts) and any(self.records()):
            raise ChainMismatch(OLD_DATABASE)
        for step in contracts[done:]:
            self.send_and_wait("admin", **step())
        for step in settings:
            wanted = step()
            if wanted:
                self.send_and_wait("admin", **wanted)
        block, digest = self.anchor() or (None, None)
        if block is None:
            raise ChainRefused("the contracts could not be created")
        row = row or ChainDeployment(id=1)
        row.genesis_hash, row.chain_id, row.addresses = genesis, self.guard(lambda: self.w3.eth.chain_id), where
        row.ready, row.anchor_block, row.anchor_hash, row.problem = True, block, digest, None
        db.add(row)
        db.commit()

    def anchor(self) -> Optional[tuple[int, str]]:
        """Number and hash of the block in which the first contract was created. No other chain has the same one."""
        def read():
            logs = self.contract("TestRupee").events.RoleGranted().get_logs(from_block=0)
            return (logs[0]["blockNumber"], "0x" + bytes(logs[0]["blockHash"]).hex()) if logs else None
        return self.guard(read)

    def records(self) -> tuple[int, int]:
        """(policies, claims) on the chain"""
        return self.guard(lambda: (self.contract("PolicyRegistry").functions.policyCount().call(),
                                   self.contract("ClaimManager").functions.claimCount().call()))

    def check_same(self, db: Session, row: ChainDeployment) -> None:
        """Raises ChainMismatch if chain and database were not made by each other. Cheap, so it is done often."""
        self.addresses = dict(row.addresses)
        if row.anchor_hash is None:                       # installed before this check existed
            found = self.anchor()
            if found is None:
                raise ChainMismatch(OTHER_CHAIN)
            row.anchor_block, row.anchor_hash = found

        def block_hash() -> Optional[str]:
            try:
                return "0x" + bytes(self.w3.eth.get_block(row.anchor_block)["hash"]).hex()
            except BlockNotFound:
                return None
        if self.guard(block_hash) != row.anchor_hash:
            raise ChainMismatch(OTHER_CHAIN)
        policies, claims = self.records()                 # a row always exists before its record on the chain
        if policies > (db.scalar(select(func.count()).select_from(Policy)) or 0) or claims > (db.scalar(select(func.count()).select_from(Claim)) or 0):
            raise ChainMismatch(OLD_DATABASE)
        if self.lost_jobs(db, only_newest=True):          # a chain can only lose its end, so the newest record shows it
            raise ChainMismatch(LOST_RECORDS)
        row.problem = None
        db.commit()

    def lost_jobs(self, db: Session, only_newest: bool = False) -> list[ChainJob]:
        """Finished work whose transaction the chain does not have any more."""
        finished = select(ChainJob).where(ChainJob.state == "done", ChainJob.tx_hash.is_not(None)).order_by(ChainJob.done_at.desc(), ChainJob.id.desc())
        return [job for job in db.scalars(finished.limit(1) if only_newest else finished).all() if self.receipt(job.tx_hash) is None]

    def attach(self, db: Session) -> bool:
        """For the API: use the contracts the worker deployed. False while they are not there yet."""
        row = db.get(ChainDeployment, 1, populate_existing=True)
        if row and row.problem:
            raise ChainMismatch(row.problem)
        if not row or not row.ready:
            return False
        self.addresses = dict(row.addresses)
        return True

    # ------------------------------------------------------------ reading

    def claim_state(self, code: str) -> str:
        return STATES[self.guard(lambda: self.contract("ClaimManager").functions.stateOf(code).call())]

    def read_claim(self, code: str) -> Optional[dict]:
        if self.claim_state(code) == "none":
            return None
        claim, decision = self.guard(lambda: self.contract("ClaimManager").functions.getClaim(code).call())
        data, state, submitted, updated = claim
        hexed = lambda value: "0x" + bytes(value).hex()  # noqa: E731
        return {
            "claim_id": data[0], "policy_id": data[1], "field_id": data[2], "crop": data[3], "cause": data[4],
            "damage_at": data[5], "damage_day": data[6], "damage_bps": None if data[7] == MANUAL_BPS else data[7],
            "photos_hash": hexed(data[8]), "account_hash": hexed(data[9]), "details_hash": hexed(data[10]),
            "previous_claim_id": data[11], "state": STATES[state], "submitted_at": submitted, "updated_at": updated,
            "amount": decision[0], "transaction_number": decision[1], "reason_type": decision[2],
            "reason_hash": hexed(decision[3]), "officer": decision[4], "decided_at": decision[5],
        }

    def policy_exists(self, code: str) -> bool:
        return self.guard(lambda: self.contract("PolicyRegistry").functions.exists(code).call())

    def read_policy(self, code: str) -> Optional[dict]:
        if not self.policy_exists(code):
            return None
        p = self.guard(lambda: self.contract("PolicyRegistry").functions.getPolicy(code).call())
        return {"policy_id": p[0], "product": p[1], "field_id": p[2], "farmer": p[3], "sum_insured": p[4],
                "paid_out": p[5], "trigger_bps": p[6], "start": p[7], "end": p[8]}

    def paid_for_claim(self, code: str) -> int:
        return self.guard(lambda: self.contract("PayoutVault").functions.paidForClaim(keccak(text=code)).call())

    def insurer_balance(self) -> int:
        return self.guard(lambda: self.contract("PayoutVault").functions.balance().call())

    def token_balance(self, wallet: str) -> int:
        return self.guard(lambda: self.contract("TestRupee").functions.balanceOf(to_checksum_address(wallet)).call())


@lru_cache
def get_chain() -> Chain:
    return Chain(get_settings().chain_rpc_url)
