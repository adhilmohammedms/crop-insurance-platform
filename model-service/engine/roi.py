"""
Insured-field boundary (region of interest).

The ONNX model has an `out_of_field_area` class, but on real captures it
routinely labels dirt roads as `damaged_corn` and neighbouring plots as crop,
and both corrupt the loss ratio. The authoritative answer to "which pixels
are the insured field" is the field boundary, not the network.

A boundary is a polygon stored in NORMALISED image coordinates
(x / width, y / height, each in [0, 1]) so it is independent of the
resolution the image is analysed at. Pixels outside it are reported as
`out_of_field_area` and never enter the damage ratio.

Accepted input:
    [[x, y], [x, y], ...]                              normalised
    {"units": "normalized", "points": [[x, y], ...]}
    {"units": "pixels", "points": [[px, py], ...]}     needs the image size
"""

from __future__ import annotations

import json
from typing import List, Optional, Sequence, Tuple, Union

import numpy as np
from PIL import Image, ImageDraw

Point = Tuple[float, float]
MAX_POINTS = 1000


class BoundaryError(ValueError):
    """The supplied field boundary is not a usable polygon."""


def parse_boundary(
    raw: Union[str, list, dict, None],
    image_size: Optional[Tuple[int, int]] = None,
) -> Optional[List[List[float]]]:
    """Validate and normalise a boundary. Returns None when nothing was given."""
    if raw is None:
        return None
    if isinstance(raw, str):
        if not raw.strip():
            return None
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise BoundaryError(f"field boundary is not valid JSON: {exc}") from exc

    units = "normalized"
    points = raw
    if isinstance(raw, dict):
        units = str(raw.get("units", "normalized")).lower()
        points = raw.get("points")

    if not isinstance(points, list) or len(points) < 3:
        raise BoundaryError("field boundary needs at least 3 [x, y] points")
    if len(points) > MAX_POINTS:
        raise BoundaryError(f"field boundary has more than {MAX_POINTS} points")

    try:
        coords = [(float(p[0]), float(p[1])) for p in points]
    except (TypeError, ValueError, IndexError) as exc:
        raise BoundaryError("every boundary point must be a pair of numbers") from exc

    if units in ("pixel", "pixels", "px"):
        if not image_size:
            raise BoundaryError("pixel boundaries need the image size")
        width, height = image_size
        coords = [(x / width, y / height) for x, y in coords]
    elif units not in ("normalized", "normalised"):
        raise BoundaryError(f"unknown boundary units '{units}'")

    for x, y in coords:
        if not (np.isfinite(x) and np.isfinite(y)) or not (-0.001 <= x <= 1.001 and -0.001 <= y <= 1.001):
            raise BoundaryError("boundary points must lie inside the image")

    coords = [(min(1.0, max(0.0, x)), min(1.0, max(0.0, y))) for x, y in coords]
    if polygon_area(coords) < 1e-4:
        raise BoundaryError("field boundary encloses (almost) no area")

    return [[round(x, 6), round(y, 6)] for x, y in coords]


def polygon_area(points: Sequence[Point]) -> float:
    """Shoelace area in the same (normalised) units."""
    xs = np.array([p[0] for p in points], dtype=np.float64)
    ys = np.array([p[1] for p in points], dtype=np.float64)
    return float(abs(np.dot(xs, np.roll(ys, -1)) - np.dot(ys, np.roll(xs, -1))) / 2.0)


def to_pixels(points: Sequence[Sequence[float]], width: int, height: int) -> List[Point]:
    return [(float(x) * width, float(y) * height) for x, y in points]


def rasterize(points: Optional[Sequence[Sequence[float]]], width: int, height: int) -> Optional[np.ndarray]:
    """Boolean mask, True inside the normalised polygon. None if no polygon."""
    if not points:
        return None
    canvas = Image.new("L", (int(width), int(height)), 0)
    ImageDraw.Draw(canvas).polygon(to_pixels(points, width, height), fill=1, outline=1)
    return np.asarray(canvas, dtype=np.uint8).astype(bool)
