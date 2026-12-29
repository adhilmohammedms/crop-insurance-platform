"""
First-run setup. Creates the secrets and the private chain's genesis file, once.

    python -m app.bootstrap

Every installation gets its own random database password, blockchain keys, notification keys and
demo passwords, kept in Docker volumes. Nothing here is ever written to the repository. Files that
already exist are left alone, so running it again is safe.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import shutil
from pathlib import Path

import rlp
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from eth_account import Account

SECRETS = Path(os.environ.get("CROP_SECRETS_DIR", "/run/crop/secrets"))
API_SECRETS = Path(os.environ.get("CROP_API_SECRETS_DIR", "/run/crop/api-secrets"))
DB_SECRET = Path(os.environ.get("CROP_DB_SECRET_DIR", "/run/crop/db-secret"))
CHAIN_CONFIG = Path(os.environ.get("CROP_CHAIN_CONFIG_DIR", "/run/crop/chain-config"))
FILES = Path(os.environ.get("CROP_FILES_DIR", "/data/files"))
APP_UID = int(os.environ.get("CROP_APP_UID", "10001"))
CHAIN_ID = int(os.environ.get("CROP_CHAIN_ID", "26120"))

# easy to read and type on a phone: no 0/O, 1/l/I
READABLE = "abcdefghjkmnpqrstuvwxyz23456789"


def new_key() -> str:
    return "0x" + secrets.token_hex(32)


def write_once(path: Path, make, mode: int = 0o600) -> bool:
    """Create the file if it does not exist. Written to a temp name first, so it is never half-written."""
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    value = make()
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(value, encoding="utf-8")
    temp.chmod(mode)
    temp.replace(path)
    print(f"created {path.name}")
    return True


def readable_password() -> str:
    return "-".join("".join(secrets.choice(READABLE) for _ in range(4)) for _ in range(3))


def demo_passwords() -> str:
    return json.dumps(
        {
            "farmer": os.environ.get("DEMO_FARMER_PASSWORD") or readable_password(),
            "officer": os.environ.get("DEMO_OFFICER_PASSWORD") or readable_password(),
        }
    )


def vapid_key() -> str:
    """Private key that signs phone notifications (Web Push)."""
    key = ec.generate_private_key(ec.SECP256R1())
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()


def vapid_public(private_pem: bytes) -> str:
    key = serialization.load_pem_private_key(private_pem, None).public_key()
    raw = key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def genesis(validator: str) -> str:
    """
    Genesis block of the private network: Hyperledger Besu with QBFT consensus and one validator.
    Transactions are free (zero base fee), so no account needs a coin balance.
    """
    extra = rlp.encode([bytes(32), [bytes.fromhex(validator[2:])], [], b"", []])
    return json.dumps(
        {
            "config": {
                "chainId": CHAIN_ID,
                "berlinBlock": 0,
                "londonBlock": 0,
                "zeroBaseFee": True,
                "contractSizeLimit": 1_000_000,
                "qbft": {
                    "blockperiodseconds": 1,
                    # do not fill the disk with empty blocks
                    "emptyblockperiodseconds": 30,
                    "epochlength": 30000,
                    "requesttimeoutseconds": 10,
                },
            },
            "nonce": "0x0",
            "timestamp": "0x0",
            "extraData": "0x" + extra.hex(),
            "gasLimit": "0x1fffffffffffff",
            "difficulty": "0x1",
            "mixHash": "0x63746963616c2062797a616e74696e65206661756c7420746f6c6572616e6365",
            "coinbase": "0x" + "0" * 40,
            "alloc": {},
        },
        indent=1,
    )


def give_to_app(folder: Path) -> None:
    """The app containers do not run as root, so hand the folder over to their user."""
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        for path in [folder, *folder.rglob("*")]:
            os.chown(path, APP_UID, APP_UID)


def main() -> None:
    write_once(SECRETS / "db_password", lambda: secrets.token_urlsafe(32))
    write_once(
        SECRETS / "chain_keys.json",
        lambda: json.dumps(
            {"admin": new_key(), "recorder": new_key(), "decider": new_key(), "farmer_seed": secrets.token_hex(32)}
        ),
    )
    write_once(SECRETS / "vapid_private.pem", vapid_key)
    write_once(SECRETS / "demo_passwords.json", demo_passwords)
    give_to_app(SECRETS)

    # The API can be reached from outside, so it gets only what it needs: no key that can write to the
    # blockchain and no key that can sign notifications. Those stay with the worker.
    API_SECRETS.mkdir(parents=True, exist_ok=True)
    seed = json.loads((SECRETS / "chain_keys.json").read_text(encoding="utf-8"))["farmer_seed"]
    write_once(API_SECRETS / "farmer_seed.json", lambda: json.dumps({"farmer_seed": seed}))
    write_once(API_SECRETS / "vapid_public.txt", lambda: vapid_public((SECRETS / "vapid_private.pem").read_bytes()))
    for name in ("db_password", "demo_passwords.json"):
        write_once(API_SECRETS / name, lambda name=name: (SECRETS / name).read_text(encoding="utf-8"))
    give_to_app(API_SECRETS)

    # the database container only gets its own password
    DB_SECRET.mkdir(parents=True, exist_ok=True)
    if not (DB_SECRET / "db_password").exists():
        shutil.copyfile(SECRETS / "db_password", DB_SECRET / "db_password")

    # the chain container only gets its own node key and the genesis file. It runs as its own user, so
    # both files are readable; no other container has this volume.
    write_once(CHAIN_CONFIG / "nodekey", new_key)
    (CHAIN_CONFIG / "nodekey").chmod(0o644)
    validator = Account.from_key((CHAIN_CONFIG / "nodekey").read_text().strip()).address
    write_once(CHAIN_CONFIG / "genesis.json", lambda: genesis(validator), mode=0o644)

    FILES.mkdir(parents=True, exist_ok=True)
    give_to_app(FILES)
    print("setup is complete")


if __name__ == "__main__":
    main()
