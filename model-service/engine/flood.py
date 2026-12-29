"""
Flood engine: full-resolution tiled inference with the 4-class flood models.

Adapted from the project's earlier segmentation engine. Kept from it, because each choice was
measured there: reflect padding at the image edge, half-overlapping tiles blended with a Tukey
window, averaging over flipped/rotated views, removal of specks, optional field outline, and
resampling to the model's own ground resolution when the image's resolution is known.

What is different here
  * The models output 4 classes: healthy crop, storm, flood, outside the field.
    Storm detection is unreliable (validation IoU 0.07), so it is never reported: a pixel labelled
    storm counts as ordinary crop.
  * flood % = flooded pixels / crop pixels. Pixels outside the field never enter the ratio.
  * Runs on the GPU when ONNX Runtime can use it, otherwise on the CPU.
"""

from __future__ import annotations

import ast
import json
import os
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
import onnxruntime as ort
from PIL import Image, ImageDraw, ImageOps

from .roi import rasterize, to_pixels

CROP, FLOOD, OUTSIDE = 0, 1, 2                 # values in the saved mask
CLASS_NAMES = ["crop", "flood", "outside"]
PALETTE = np.array([[60, 180, 75], [18, 104, 196], [128, 128, 128]], dtype=np.uint8)

# Elements of the 8 flips/rotations. 2 views = original + its left-right/up-down mirror image.
VIEWS: Dict[int, Tuple[int, ...]] = {1: (0,), 2: (0, 6), 4: (0, 2, 4, 6), 8: tuple(range(8))}

RAM_BUDGET_BYTES = int(os.environ.get("SCAN_RAM_BUDGET_MB", "600")) * 1_000_000
DEFAULT_VIEWS = int(os.environ.get("SCAN_VIEWS", "2"))
DEFAULT_OVERLAP_PERCENT = float(os.environ.get("SCAN_OVERLAP_PERCENT", "50"))
MAX_MODEL_RUNS = int(os.environ.get("SCAN_MAX_MODEL_RUNS", "600"))
MAX_WORKING_PIXELS = int(float(os.environ.get("SCAN_MAX_MEGAPIXELS", "60")) * 1_000_000)
OVERLAY_MAX_SIDE = 1600
_ROWS = 512


class Cancelled(Exception):
    """The caller went away while a scan was running."""


@dataclass
class FloodResult:
    width: int
    height: int
    crop_pixels: int
    flood_pixels: int
    outside_pixels: int
    flood_percentage: Optional[float]          # None when no crop was found in the image
    view_flood_percentages: List[float] = field(default_factory=list)
    mean_confidence: float = 0.0
    low_confidence_fraction: float = 0.0
    tiles: int = 0
    views: int = 1
    model_runs: int = 0
    tile_size: int = 512
    overlap_percent: float = 0.0
    inference_scale: float = 1.0
    scale_matched: bool = False
    working_width: int = 0
    working_height: int = 0
    outline_applied: bool = False
    seconds: float = 0.0
    provider: str = ""


# ============================================================
# METADATA HELPERS
# ============================================================


def read_metadata(session: ort.InferenceSession) -> dict:
    raw_metadata = session.get_modelmeta().custom_metadata_map
    metadata = {}
    for key, value in raw_metadata.items():
        try:
            metadata[key] = json.loads(value)
        except json.JSONDecodeError:
            try:
                metadata[key] = ast.literal_eval(value)
            except Exception:
                metadata[key] = value
    return metadata


def get_class_names(metadata: dict, number_of_classes: int) -> List[str]:
    class_names = metadata.get("class_names")

    if class_names is None:
        return [f"class_{i}" for i in range(number_of_classes)]

    if isinstance(class_names, list):
        class_names = class_names[0]

    result = []
    for i in range(number_of_classes):
        name = class_names.get(str(i), class_names.get(i, f"class_{i}"))
        result.append(name)
    return result


def static_dimension(value, default: int) -> int:
    """ONNX dimensions may be symbolic strings; fall back to a default."""
    if isinstance(value, int):
        return value
    return default


def overlap_percent_to_pixels(tile_size: int, overlap_percent: float) -> int:
    """
    Deepness stores `tiles_overlap` as a percentage of the tile size.
    Clamped to [0, 80] % so the stride can never collapse to zero.
    """
    pct = max(0.0, min(80.0, float(overlap_percent)))
    overlap = int(round(tile_size * pct / 100.0))
    return max(0, min(tile_size - 1, overlap))


# ============================================================
# TILE GRID
# ============================================================


def generate_positions(image_length: int, tile_size: int, overlap: int) -> List[int]:
    stride = tile_size - overlap

    if stride <= 0:
        raise ValueError("Tile overlap must be smaller than tile size.")

    if image_length <= tile_size:
        return [0]

    positions: List[int] = []
    position = 0

    while True:
        positions.append(position)

        if position + tile_size >= image_length:
            break

        position += stride

        # Force the final tile against the image boundary.
        if position + tile_size > image_length:
            position = image_length - tile_size

    return positions


# ============================================================
# TILE BLENDING WINDOW
# ============================================================


def _tukey_1d(length: int, taper: int) -> np.ndarray:
    """
    Flat-topped cosine window: 1.0 across the tile core, a raised-cosine
    ramp across the `taper` pixels at each end.  taper == 0 -> all ones.
    """
    w = np.ones(length, dtype=np.float32)
    taper = int(max(0, min(taper, length // 2)))
    if taper == 0:
        return w
    ramp = 0.5 * (
        1.0 - np.cos(np.pi * (np.arange(1, taper + 1, dtype=np.float32) / (taper + 1)))
    )
    w[:taper] = ramp
    w[length - taper :] = ramp[::-1]
    return w


def tile_weight(
    tile_height: int,
    tile_width: int,
    taper: int,
    touches_left: bool,
    touches_right: bool,
    touches_top: bool,
    touches_bottom: bool,
    floor: float = 1e-3,
) -> np.ndarray:
    """
    2-D separable Tukey window.  The taper is disabled on any side that sits
    on the image border - those pixels have no neighbouring tile to hand
    over to, so down-weighting them would starve the image edges.
    """
    taper = int(max(0, min(taper, min(tile_height, tile_width) // 2)))

    wy = _tukey_1d(tile_height, taper)
    wx = _tukey_1d(tile_width, taper)

    if taper:
        if touches_top:
            wy[:taper] = 1.0
        if touches_bottom:
            wy[tile_height - taper :] = 1.0
        if touches_left:
            wx[:taper] = 1.0
        if touches_right:
            wx[tile_width - taper :] = 1.0

    w = np.outer(wy, wx).astype(np.float32)
    np.maximum(w, floor, out=w)
    return w


# ============================================================
# TEST-TIME VIEWS
# ============================================================


def apply_view(x: np.ndarray, k: int) -> np.ndarray:
    """x: [N, C, H, W]. Element k of D4: mirror (k >= 4), then rotate k%4 x 90 deg."""
    if k >= 4:
        x = x[..., ::-1]
    return np.rot90(x, k % 4, axes=(2, 3))


def invert_view(y: np.ndarray, k: int) -> np.ndarray:
    """Exact inverse of `apply_view` for the same k."""
    y = np.rot90(y, -(k % 4), axes=(2, 3))
    if k >= 4:
        y = y[..., ::-1]
    return y


# ============================================================
# SMALL-SEGMENT REMOVAL  (metadata: seg_small_segment)
# ============================================================

_SHIFTS = (
    (1, 0), (-1, 0), (0, 1), (0, -1),
    (1, 1), (1, -1), (-1, 1), (-1, -1),
)


def _shift_into(dst: np.ndarray, src: np.ndarray, dy: int, dx: int) -> None:
    h, w = src.shape
    dst[...] = 0
    dst[
        max(dy, 0) : h + min(dy, 0), max(dx, 0) : w + min(dx, 0)
    ] = src[max(-dy, 0) : h + min(-dy, 0), max(-dx, 0) : w + min(-dx, 0)]


def small_component_mask(binary: np.ndarray, min_size: int, rows: int = _ROWS) -> np.ndarray:
    """
    Return the pixels that belong to 8-connected components of `binary` strictly smaller than `min_size`.

    Works on bands of rows, because the labels of a whole 60-megapixel image would need 3 GB. A small
    component is at most `min_size - 1` rows high, so with that many extra rows above and below, every
    one that touches the band is seen completely. What reaches the edge of the band may go on outside it
    and is left to the neighbouring band.
    """
    height = binary.shape[0]
    if min_size <= 1:
        return np.zeros(binary.shape, dtype=bool)
    out = np.zeros(binary.shape, dtype=bool)
    for top in range(0, height, rows):
        bottom = min(height, top + rows)
        first, last = max(0, top - min_size), min(height, bottom + min_size)
        found = _small_components(binary[first:last], min_size, cut_above=first > 0, cut_below=last < height)
        out[top:bottom] = found[top - first:bottom - first]
    return out


def _small_components(binary: np.ndarray, min_size: int, cut_above: bool, cut_below: bool) -> np.ndarray:
    """

    Bounded label propagation instead of scipy/opencv, so the backend keeps
    its dependency set.  A component of size s converges in at most s-1
    hops; a label is only accepted for removal when its pixel set is closed
    under the 8-neighbourhood, which a partially-propagated fragment of a
    bigger blob never is.  Large components can therefore never be removed.
    """
    if not binary.any():
        return np.zeros(binary.shape, dtype=bool)

    h, w = binary.shape
    labels = np.where(binary, np.arange(h * w, dtype=np.int32).reshape(h, w) + 1, 0)
    scratch = np.zeros_like(labels)

    for _ in range(int(min_size)):
        nxt = labels.copy()
        for dy, dx in _SHIFTS:
            _shift_into(scratch, labels, dy, dx)
            np.maximum(nxt, scratch, out=nxt)
        nxt[~binary] = 0
        if np.array_equal(nxt, labels):
            break
        labels = nxt

    impure = np.zeros(binary.shape, dtype=bool)
    for dy, dx in _SHIFTS:
        _shift_into(scratch, labels, dy, dx)
        impure |= binary & (scratch != 0) & (scratch != labels)

    bad_labels = np.unique(np.concatenate([labels[impure], labels[0] if cut_above else labels[0, :0], labels[-1] if cut_below else labels[0, :0]]))

    uniq, counts = np.unique(labels[binary], return_counts=True)
    candidates = uniq[counts < int(min_size)]
    if bad_labels.size:
        candidates = candidates[~np.isin(candidates, bad_labels)]
    if candidates.size == 0:
        return np.zeros(binary.shape, dtype=bool)

    return np.isin(labels, candidates) & binary


# ============================================================
# TILE PREPROCESSING
# ============================================================


def pad_tile_array(tile: np.ndarray, height: int, width: int, mode: str = "reflect") -> np.ndarray:
    """
    Pad an HWC tile on the bottom/right to the model input size.

    "reflect" mirrors real field texture into the padding (numpy repeats the
    reflection when the pad is wider than the tile).  A 1-px-wide strip
    cannot be reflected, so it falls back to edge replication.
    """
    h, w = tile.shape[:2]
    if h == height and w == width:
        return tile
    pad = ((0, height - h), (0, width - w), (0, 0))
    if mode == "reflect" and h > 1 and w > 1:
        return np.pad(tile, pad, mode="reflect")
    if mode == "zero":
        return np.pad(tile, pad, mode="constant")
    return np.pad(tile, pad, mode="edge")


def _tile_tensor(
    tile_uint8: np.ndarray,
    tile_height: int,
    tile_width: int,
    channels: int,
    mean: Sequence[float],
    std: Sequence[float],
    pad_mode: str,
) -> np.ndarray:
    array = tile_uint8[:, :, :channels].astype(np.float32) / 255.0
    array = pad_tile_array(array, tile_height, tile_width, pad_mode)
    # Metadata-driven standardisation; this model ships none, so it is the
    # Deepness default identity (0..1 input, verified against the model).
    array = (array - np.asarray(mean, dtype=np.float32)) / np.asarray(std, dtype=np.float32)
    return np.ascontiguousarray(array.transpose(2, 0, 1)[None], dtype=np.float32)


# ============================================================
# OVERLAY
# ============================================================


def _erode(mask: np.ndarray, iterations: int) -> np.ndarray:
    out = mask
    for _ in range(max(1, iterations)):
        p = np.pad(out, 1, mode="edge")
        out = out & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]
    return out


def render_overlay(rgb: np.ndarray, mask: np.ndarray, outline_px=None) -> Image.Image:
    """
    Flooded crop is tinted blue with a solid edge, the area outside the field is greyed out and
    healthy crop is left as captured. Every blue pixel is a pixel counted as flooded.
    """
    height, width = mask.shape
    thickness = max(1, int(round(min(height, width) / 700)))
    flood, outside = mask == FLOOD, mask == OUTSIDE
    out = rgb.astype(np.float32)
    out[flood] = 0.42 * out[flood] + 0.58 * PALETTE[FLOOD].astype(np.float32)
    if outside.any():
        out[outside] = 0.45 * out[outside].mean(axis=1, keepdims=True) + 0.55 * PALETTE[OUTSIDE]
    out[flood & ~_erode(flood, thickness)] = PALETTE[FLOOD]
    image = Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))
    if outline_px:
        ImageDraw.Draw(image).line(list(outline_px) + [outline_px[0]], fill=(255, 205, 40), width=thickness + 2)
    return image


# ============================================================
# ENGINE
# ============================================================


def pick_providers() -> List[str]:
    """GPU first when ONNX Runtime was installed with GPU support, CPU always as the fallback."""
    if os.environ.get("SCAN_DEVICE", "auto").lower() == "cpu":
        return ["CPUExecutionProvider"]
    available = ort.get_available_providers()
    if "CUDAExecutionProvider" in available and hasattr(ort, "preload_dlls"):
        ort.preload_dlls()                       # the CUDA libraries that pip installed next to it
    return [p for p in ("CUDAExecutionProvider",) if p in available] + ["CPUExecutionProvider"]


class FloodSegmenter:
    """Loads one ONNX model and scans whole images with it."""

    def __init__(self, model_path: str | Path):
        self.path = Path(model_path)
        options = ort.SessionOptions()
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        threads = int(os.environ.get("SCAN_THREADS", "0"))
        if threads:
            options.intra_op_num_threads = threads
        self.session = ort.InferenceSession(str(self.path), sess_options=options, providers=pick_providers())
        self.provider = self.session.get_providers()[0]
        info = self.session.get_inputs()[0]
        self.input_name = info.name
        _, channels, height, width = info.shape
        self.channels = static_dimension(channels, 3)
        self.tile = static_dimension(height, 512)
        if static_dimension(width, 512) != self.tile:
            raise ValueError("the model must take square tiles")
        self.metadata = read_metadata(self.session)
        outputs = self.session.get_outputs()[0].shape[1]
        self.classes = get_class_names(self.metadata, outputs if isinstance(outputs, int) else 4)
        missing = {"healthy_corn", "flood_damage", "out_of_field_area"} - set(self.classes)
        if missing:
            raise ValueError(f"not a flood model, missing classes: {sorted(missing)}")
        # healthy and storm are both ordinary crop here
        self.lookup = np.full(256, CROP, dtype=np.uint8)
        self.lookup[self.classes.index("flood_damage")] = FLOOD
        self.lookup[self.classes.index("out_of_field_area")] = OUTSIDE
        self.version = str(self.metadata.get("model_version", self.path.stem))
        self.bands = str(self.metadata.get("input_bands", ""))
        self.threshold = float(self.metadata.get("seg_thresh", 0.5))
        self.min_segment = int(self.metadata.get("seg_small_segment", 0) or 0)
        cm = self.metadata.get("resolution")
        self.resolution_m: Optional[float] = float(cm) / 100.0 if cm else None
        self._lock = threading.Lock()

    def _predict(self, tensor: np.ndarray) -> np.ndarray:
        return self.session.run(None, {self.input_name: np.ascontiguousarray(tensor)})[0]

    def plan(self, width: int, height: int, views: int, overlap: float, max_runs: int):
        """Tile grid and number of views. Big images step down in views first, then in overlap."""
        ladder = [(v, overlap) for v in (8, 4, 2, 1) if v <= views] + [(1, 20.0), (1, 0.0)]
        for count, percent in ladder:
            pixels = overlap_percent_to_pixels(self.tile, percent)
            xs, ys = generate_positions(width, self.tile, pixels), generate_positions(height, self.tile, pixels)
            if len(xs) * len(ys) * count <= max_runs:
                break
        return count, percent, xs, ys

    def run(
        self,
        image_path: str | Path,
        out_dir: str | Path,
        gsd_m: Optional[float] = None,
        outline: Optional[Sequence[Sequence[float]]] = None,
        views: Optional[int] = None,
        overlap_percent: Optional[float] = None,
        max_model_runs: Optional[int] = None,
        progress: Optional[Callable[[int, int], None]] = None,
    ) -> FloodResult:
        with self._lock:
            return self._run(Path(image_path), Path(out_dir), gsd_m, outline, views or DEFAULT_VIEWS,
                             DEFAULT_OVERLAP_PERCENT if overlap_percent is None else overlap_percent,
                             max_model_runs or MAX_MODEL_RUNS, progress)

    def _run(self, image_path, out_dir, gsd_m, outline, views, overlap, max_runs, progress) -> FloodResult:
        if views not in VIEWS:
            raise ValueError(f"views must be one of {sorted(VIEWS)}")
        started = time.time()

        # ---- load, upright, transparent pixels are "no data"
        with Image.open(image_path) as opened:
            upright = ImageOps.exif_transpose(opened)
            alpha = None
            if upright.mode in ("RGBA", "LA", "PA") or (upright.mode == "P" and "transparency" in upright.info):
                rgba = upright.convert("RGBA")
                alpha = np.asarray(rgba.getchannel("A"))
                original = rgba.convert("RGB")
            else:
                original = upright.convert("RGB")
        width, height = original.size
        nodata = alpha == 0 if alpha is not None and (alpha == 0).any() else None
        inside = rasterize(outline, width, height)
        valid = inside
        if nodata is not None:
            valid = ~nodata if valid is None else (valid & ~nodata)

        # ---- bring the image to the resolution the model was trained at, when it is known
        scale, matched, image = 1.0, False, original
        if gsd_m and gsd_m > 0 and self.resolution_m:
            matched = True
            factor = gsd_m / self.resolution_m
            if width * height * factor * factor > MAX_WORKING_PIXELS:
                factor, matched = (MAX_WORKING_PIXELS / (width * height)) ** 0.5, False
            if abs(factor - 1.0) > 0.05:
                scale = factor
                size = (max(1, round(width * factor)), max(1, round(height * factor)))
                image = original.resize(size, Image.BICUBIC if factor > 1 else Image.LANCZOS)
        w, h = image.size
        resampled = (w, h) != (width, height)
        valid_work = valid
        if valid is not None and resampled:
            valid_work = np.asarray(Image.fromarray(valid.astype(np.uint8) * 255).resize((w, h), Image.NEAREST)) > 127

        # ---- tiles
        views, overlap, xs, ys = self.plan(w, h, views, overlap, max_runs)
        ks = VIEWS[views]
        taper = overlap_percent_to_pixels(self.tile, overlap) // 2
        total = len(xs) * len(ys)
        c, tile = len(self.classes), self.tile
        tmp = tempfile.mkdtemp(prefix="scan-") if (c + 1) * h * w * 4 > RAM_BUDGET_BYTES else None
        arrays: List[str] = []

        def allocate(shape):
            if tmp is None:
                return np.zeros(shape, dtype=np.float32)
            path = os.path.join(tmp, f"{len(arrays)}.f32")
            arrays.append(path)
            return np.memmap(path, dtype=np.float32, mode="w+", shape=shape)

        def geometry(x, y):
            aw, ah = min(tile, w - x), min(tile, h - y)
            return aw, ah, tile_weight(ah, aw, taper, x == 0, x + aw >= w, y == 0, y + ah >= h)

        try:
            score, weight = allocate((c, h, w)), allocate((h, w))
            for y in ys:
                for x in xs:
                    aw, ah, win = geometry(x, y)
                    weight[y:y + ah, x:x + aw] += win
            np.maximum(weight, 1e-6, out=weight)

            pixels = np.asarray(image, dtype=np.uint8)
            view_flood, view_crop = np.zeros(views), np.zeros(views)
            done = 0
            if progress:
                progress(0, total)
            for y in ys:
                for x in xs:
                    aw, ah, win = geometry(x, y)
                    tensor = _tile_tensor(pixels[y:y + ah, x:x + aw], tile, tile, self.channels,
                                          [0.0] * self.channels, [1.0] * self.channels, "reflect")
                    share = win / np.asarray(weight[y:y + ah, x:x + aw])
                    if valid_work is not None:
                        share = share * valid_work[y:y + ah, x:x + aw]
                    fused = np.zeros((c, tile, tile), dtype=np.float32)
                    for i, k in enumerate(ks):
                        out = np.ascontiguousarray(invert_view(self._predict(apply_view(tensor, k)), k)[0], dtype=np.float32)
                        fused += out
                        label = self.lookup[out[:, :ah, :aw].argmax(axis=0)]
                        view_flood[i] += float(share[label == FLOOD].sum())
                        view_crop[i] += float(share[label != OUTSIDE].sum())
                    score[:, y:y + ah, x:x + aw] += fused[:, :ah, :aw] / views * win
                    done += 1
                    if progress:
                        progress(done, total)

            # ---- blended probabilities -> one class per pixel
            labels = np.empty((h, w), dtype=np.uint8)
            conf_sum, low, counted = 0.0, 0, 0
            for r0 in range(0, h, _ROWS):
                r1 = min(h, r0 + _ROWS)
                block = np.asarray(score[:, r0:r1]) / np.asarray(weight[r0:r1])[None]
                score[:, r0:r1] = block
                labels[r0:r1] = block.argmax(axis=0)
                conf = block.max(axis=0)
                if valid_work is not None:
                    conf = conf[valid_work[r0:r1]]
                conf_sum += float(conf.sum())
                low += int(np.count_nonzero(conf < self.threshold))
                counted += conf.size

            # ---- drop specks: tiny segments take their runner-up class
            if self.min_segment > 1:
                specks = np.zeros(labels.shape, dtype=bool)
                for index in range(c):
                    specks |= small_component_mask(labels == index, self.min_segment)
                if specks.any():
                    rows, cols = np.nonzero(specks)
                    p = np.asarray(score[:, rows, cols]).copy()
                    p[labels[rows, cols], np.arange(rows.size)] = -1.0
                    labels[rows, cols] = p.argmax(axis=0).astype(np.uint8)
            mask = self.lookup[labels]
            del score, weight
        finally:
            for path in arrays:
                try:
                    os.unlink(path)
                except OSError:
                    pass
            if tmp:
                try:
                    os.rmdir(tmp)
                except OSError:
                    pass

        # ---- back to the original pixel grid (majority of the covered pixels)
        if resampled:
            method = Image.BOX if scale > 1 else Image.BILINEAR
            votes = np.stack([
                np.asarray(Image.fromarray((mask == i).astype(np.uint8) * 255).resize((width, height), method))
                for i in range(3)
            ])
            mask = votes.argmax(axis=0).astype(np.uint8)
            del votes
        if valid is not None:
            mask[~valid] = OUTSIDE

        counts = np.bincount(mask.ravel(), minlength=3)
        crop, flood = int(counts[CROP] + counts[FLOOD]), int(counts[FLOOD])

        # ---- files: exact mask, plus a photo/overlay pair for the before-after slider
        out_dir.mkdir(parents=True, exist_ok=True)
        picture = Image.fromarray(mask, mode="P")
        picture.putpalette([int(v) for v in PALETTE.ravel()] + [0] * (768 - PALETTE.size))
        picture.save(out_dir / "mask.png")
        small, small_mask = original, mask
        if max(width, height) > OVERLAY_MAX_SIDE:
            ratio = OVERLAY_MAX_SIDE / max(width, height)
            size = (max(1, round(width * ratio)), max(1, round(height * ratio)))
            small = original.resize(size, Image.LANCZOS)
            small_mask = np.asarray(Image.fromarray(mask).resize(size, Image.NEAREST))
        outline_px = to_pixels(outline, *small.size) if outline else None
        render_overlay(np.asarray(small), small_mask, outline_px).save(out_dir / "flood.jpg", quality=88)
        small.save(out_dir / "photo.jpg", quality=88)

        return FloodResult(
            width=width, height=height, crop_pixels=crop, flood_pixels=flood, outside_pixels=int(counts[OUTSIDE]),
            flood_percentage=round(flood / crop * 100.0, 2) if crop else None,
            view_flood_percentages=[round(float(f / t * 100.0), 2) if t > 0 else 0.0 for f, t in zip(view_flood, view_crop)],
            mean_confidence=round(conf_sum / counted, 4) if counted else 0.0,
            low_confidence_fraction=round(low / counted, 4) if counted else 0.0,
            tiles=total, views=views, model_runs=total * views, tile_size=tile, overlap_percent=overlap,
            inference_scale=round(scale, 4), scale_matched=matched, working_width=w, working_height=h,
            outline_applied=inside is not None, seconds=round(time.time() - started, 1), provider=self.provider,
        )
