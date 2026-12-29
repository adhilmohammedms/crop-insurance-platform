"""
Fingerprints written on the blockchain. A fingerprint changes completely if the data changes, but it
does not reveal the data. Account numbers and texts are mixed with a secret per-farmer salt first,
because short numbers could otherwise be guessed by trying them all.
"""

from __future__ import annotations

import hashlib
import json
from typing import Iterable, Optional


def fingerprint(data) -> str:
    text = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return "0x" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def photos_hash(files: Iterable[tuple[str, str]]) -> str:
    """files: (kind, sha256 of the original file)"""
    return fingerprint({"files": sorted([list(f) for f in files])})


def account_hash(salt: str, name: str, number: str, bank_code: str) -> str:
    return fingerprint({"salt": salt, "name": name, "number": number, "bank": bank_code})


def details_hash(salt: str, description: str, damage_at_iso: str, scan: Optional[dict]) -> str:
    return fingerprint({"salt": salt, "description": description, "damage_at": damage_at_iso, "scan": scan})


def reason_hash(salt: str, claim_code: str, reason: str) -> str:
    return fingerprint({"salt": salt, "claim": claim_code, "reason": reason})


def sha256_file(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()
