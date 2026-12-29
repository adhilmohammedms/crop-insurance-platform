"""
The evidence of a claim, and its fingerprints.

Evidence can only grow: the officer may add an aerial image, and flood checks finish later. So what the
blockchain holds is either the evidence as it is now or an earlier, smaller version of it. Anything else
means that something recorded was changed afterwards.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any, Optional

from .. import hashes
from ..models import Claim, ClaimFile, Scan
from . import files as store


def iso(moment: dt.datetime) -> str:
    return moment.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def done_scans(claim: Claim) -> list[Scan]:
    """Finished checks, the newest first. The newest one counts."""
    return sorted((s for s in claim.scans if s.state == "done"), key=lambda s: s.finished_at or s.created_at, reverse=True)


def latest_scan(claim: Claim) -> Optional[Scan]:
    return next(iter(done_scans(claim)), None)


def scan_files(scan: Scan) -> dict[str, Any]:
    """The flood map (exact, made by the model) and the two pictures people look at."""
    folder = store.scan_dir(scan.source_id or scan.id)
    return {"map": [store.absolute(f"{folder}/mask.png")], "shown": [store.absolute(f"{folder}/photo.jpg"), store.absolute(f"{folder}/flood.jpg")]}


def file_entry(file: ClaimFile, sha256: str, shown: Optional[str]) -> Any:
    if file.shown_sha256 is None:                 # stored before the small pictures were fingerprinted too
        return (file.kind, sha256)
    return {"kind": file.kind, "sha256": sha256, "shown": shown, "type": file.image_type,
            "taken": iso(file.taken_at) if file.taken_at else None,
            "place": [file.latitude, file.longitude] if file.latitude is not None else None}


def scan_entry(scan: Optional[Scan], map_sha256: Optional[str], shown: Optional[str]) -> Optional[dict]:
    if scan is None:
        return None
    result = scan.result or {}
    entry = {"id": str(scan.id), "flood_bps": scan.flood_bps, "model": (result.get("model") or {}).get("version"), "map": map_sha256}
    if "shown_sha256" in result:
        entry |= {"shown": shown, "result": hashes.fingerprint(result)}
    return entry


def _digest(paths: list) -> str:
    return hashes.sha256_file(*paths) if all(p.is_file() for p in paths) else "missing"


@dataclass
class Match:
    """Which version of the evidence the blockchain holds: 0 is the present one, 1 the one before, and so on."""
    photos: Optional[int]
    details: Optional[int]
    damage_bps: Optional[int]

    @property
    def known(self) -> bool:
        return self.photos is not None and self.details is not None

    @property
    def current(self) -> bool:
        return self.photos == 0 and self.details == 0


class Evidence:
    """
    from_disk=False trusts the fingerprints stored with the rows (they were just written).
    from_disk=True works everything out again from the bytes on the disk.
    """

    def __init__(self, claim: Claim, from_disk: bool = False):
        self.claim, self.missing = claim, 0
        # what the farmer sent comes first, then what was added, in that order
        self.files = sorted(claim.files, key=lambda f: (f.uploaded_by != claim.farmer_id, f.created_at))
        self.sent = sum(f.uploaded_by == claim.farmer_id for f in self.files)
        self.entries = []
        for file in self.files:
            sha256, shown = file.sha256, file.shown_sha256
            if from_disk:
                sha256 = _digest([store.absolute(file.path)])
                shown = _digest([store.shown_path(file, v) for v in ("preview", "thumb")]) if file.shown_sha256 else None
                self.missing += "missing" in (sha256, shown)
            self.entries.append(file_entry(file, sha256, shown))
        self.scans: list[Optional[Scan]] = [*(done_scans(claim) if claim.cause == "flood" else []), None]
        self.scan_entries = []
        for scan in self.scans:
            map_sha256 = shown = None
            if scan is not None:
                result = scan.result or {}
                map_sha256, shown = result.get("mask_sha256"), result.get("shown_sha256")
                if from_disk:
                    paths = scan_files(scan)
                    map_sha256, shown = _digest(paths["map"]), _digest(paths["shown"]) if shown else None
            self.scan_entries.append(scan_entry(scan, map_sha256, shown))

    # ------------------------------------------------------------ as it is now

    @property
    def damage_bps(self) -> Optional[int]:
        return self.scans[0].flood_bps if self.scans[0] else None

    def photos_hash(self, count: Optional[int] = None) -> str:
        return hashes.photos_hash(self.entries[:count])

    def details_hash(self, version: int = 0, with_time: bool = True) -> str:
        c = self.claim
        return hashes.details_hash(c.farmer.salt, c.description, iso(c.damage_at), self.scan_entries[version],
                                   iso(c.submitted_at) if with_time else None)

    # ------------------------------------------------------------ compared with the blockchain

    def match(self, record: dict) -> Match:
        total = len(self.entries)
        photos = next((back for back in range(0, total - self.sent + 1) if self.photos_hash(total - back) == record["photos_hash"]), None)
        details = next((version for version in range(len(self.scans)) for with_time in (True, False)
                        if self.details_hash(version, with_time) == record["details_hash"]), None)
        scan = self.scans[details] if details is not None else self.scans[0]
        return Match(photos, details, scan.flood_bps if scan else None)
