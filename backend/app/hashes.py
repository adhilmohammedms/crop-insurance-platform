"""
Fingerprints written on the blockchain. A fingerprint changes completely if the data changes, but it
does not reveal the data. Account numbers and texts are mixed with a secret per-farmer salt first,
because short numbers could otherwise be guessed by trying them all.
"""

from __future__ import annotations

import hashlib
import json
from typing import Iterable, Optional


def _plain(data):
    """-0.0 becomes 0.0, as PostgreSQL does it when the value is stored."""
    if isinstance(data, dict):
        return {key: _plain(value) for key, value in data.items()}
    if isinstance(data, (list, tuple)):
        return [_plain(value) for value in data]
    return 0.0 if isinstance(data, float) and data == 0 else data


def canonical(data) -> str:
    return json.dumps(_plain(data), sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def fingerprint(data) -> str:
    return "0x" + hashlib.sha256(canonical(data).encode("utf-8")).hexdigest()


def photos_hash(files: Iterable) -> str:
    """One entry per picture, see services/evidence.py. The order in which they were added does not matter."""
    return fingerprint({"files": sorted((list(f) if isinstance(f, tuple) else f for f in files), key=canonical)})


def account_hash(salt: str, name: str, number: str, bank_code: str) -> str:
    return fingerprint({"salt": salt, "name": name, "number": number, "bank": bank_code})


def details_hash(salt: str, description: str, damage_at_iso: str, scan: Optional[dict], sent_at_iso: Optional[str]) -> str:
    """Claims from before December 2026 were fingerprinted without the moment of sending (sent_at_iso is None)."""
    data = {"salt": salt, "description": description, "damage_at": damage_at_iso, "scan": scan}
    return fingerprint({**data, "sent_at": sent_at_iso} if sent_at_iso else data)


def reason_hash(salt: str, claim_code: str, reason: str) -> str:
    return fingerprint({"salt": salt, "claim": claim_code, "reason": reason})


def sha256_file(*paths) -> str:
    """Of one file, or of several one after the other."""
    digest = hashlib.sha256()
    for path in paths:
        with open(path, "rb") as handle:
            while chunk := handle.read(1 << 20):
                digest.update(chunk)
    return digest.hexdigest()
