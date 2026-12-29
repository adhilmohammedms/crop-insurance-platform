"""
Model service: runs one flood scan at a time and streams its progress.

Internal service, only the backend worker can reach it. It shares the uploads folder with the backend,
so images are passed as paths inside that folder.
"""

from __future__ import annotations

import json
import os
import queue
import threading
from dataclasses import asdict
from pathlib import Path
from typing import List, Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from engine.flood import Cancelled, FloodSegmenter
from engine.gsd import GsdInfo, read_image_gsd
from engine.image_type import guess_image_type
from engine.quality import build_quality_report
from engine.roi import BoundaryError, parse_boundary

FILES = Path(os.environ.get("CROP_FILES_DIR", "/data/files")).resolve()
MODELS = Path(os.environ.get("CROP_MODELS_DIR", "/models"))
NAMES = {"infrared": "flood_infrared.onnx", "colour": "flood_colour.onnx"}

app = FastAPI(title="Flood model service", docs_url=None, redoc_url=None, openapi_url=None)
_loaded: dict[str, FloodSegmenter] = {}
_load_lock = threading.Lock()
_busy = threading.Lock()


class ScanRequest(BaseModel):
    image: str
    out_dir: str
    image_type: Literal["infrared", "colour"]
    outline: Optional[List[List[float]]] = None
    gsd_m: Optional[float] = None                 # metres per pixel, if a person entered it


def inside_files(relative: str) -> Path:
    path = (FILES / relative).resolve()
    if not path.is_relative_to(FILES) or path == FILES:
        raise HTTPException(400, "bad path")
    return path


def load(image_type: str) -> FloodSegmenter:
    """Models are loaded on first use and kept, so an idle server stays small."""
    with _load_lock:
        if image_type not in _loaded:
            _loaded[image_type] = FloodSegmenter(MODELS / NAMES[image_type])
        return _loaded[image_type]


@app.get("/health")
def health() -> dict:
    return {
        "ok": True,
        "busy": _busy.locked(),
        "models": {kind: (MODELS / name).is_file() for kind, name in NAMES.items()},
    }


def scan(request: ScanRequest, image: Path, out_dir: Path, report) -> dict:
    segmenter = load(request.image_type)
    outline = parse_boundary(request.outline)
    ground = read_image_gsd(str(image))
    if request.gsd_m:
        ground = GsdInfo(gsd_m=request.gsd_m, source="entered", detail="Entered by the insurance officer", is_measured=False,
                         gimbal_pitch_deg=ground.gimbal_pitch_deg if ground else None, oblique=ground.oblique if ground else None)
    metres = ground.gsd_m if ground else None
    seg = segmenter.run(image, out_dir, gsd_m=metres, outline=outline, progress=report)
    looks = guess_image_type(str(image))
    quality = build_quality_report(seg, ground.source if metres else None, ground.oblique if ground else None,
                                   segmenter.resolution_m)
    if looks["guess"] not in (None, request.image_type):
        quality["review_recommended"] = True
        quality["flags"].insert(0, {
            "code": "type_mismatch", "severity": "review",
            "message": "This file does not look like the image type that was chosen, so the result may be meaningless.",
        })
    result = asdict(seg)
    result.update(
        image_type=request.image_type,
        looks_like=looks,
        quality=quality,
        ground_resolution=ground.to_dict() if ground else None,
        model={
            "file": segmenter.path.name,
            "version": segmenter.version,
            "test_model": segmenter.metadata.get("test_model") in (True, "true", 1),
            "experimental": True,
            "resolution_m": segmenter.resolution_m,
        },
    )
    return result


@app.post("/scan")
def start_scan(request: ScanRequest) -> StreamingResponse:
    image, out_dir = inside_files(request.image), inside_files(request.out_dir)
    if not image.is_file():
        raise HTTPException(404, "image not found")
    if not (MODELS / NAMES[request.image_type]).is_file():
        raise HTTPException(424, "model not installed")
    if not _busy.acquire(blocking=False):
        raise HTTPException(409, "busy")

    events: queue.Queue = queue.Queue()
    stop = threading.Event()

    def report(done: int, total: int) -> None:
        if stop.is_set():
            raise Cancelled()
        events.put({"progress": round(done / max(1, total), 4), "done": done, "total": total})

    def work() -> None:
        try:
            events.put({"result": scan(request, image, out_dir, report)})
        except Cancelled:
            events.put({"error": "cancelled"})
        except BoundaryError as exc:
            events.put({"error": f"outline: {exc}"})
        except Exception as exc:  # noqa: BLE001 - reported to the worker, which marks the scan as failed
            events.put({"error": f"{type(exc).__name__}: {exc}"})
        finally:
            _busy.release()
            events.put(None)

    # started here and not inside the answer: if the caller hangs up before reading, the lock is still released
    threading.Thread(target=work, daemon=True).start()

    def stream():
        try:
            while True:
                try:
                    event = events.get(timeout=5)
                except queue.Empty:
                    yield '{"alive": true}\n'       # keeps the connection open during a slow tile
                    continue
                if event is None:
                    return
                yield json.dumps(event) + "\n"
        finally:
            stop.set()                              # the worker went away: stop at the next tile

    return StreamingResponse(stream(), media_type="application/x-ndjson")
