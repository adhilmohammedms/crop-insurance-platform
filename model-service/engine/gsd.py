"""
Ground sample distance (GSD) read from the image file itself.

The segmentation model was trained at 3 cm/pixel and is very sensitive to
scale: the same field photo run at the wrong scale can lose most of its
damaged area (see README, "Scale matters"). A GSD that nobody measured must
never be invented, but real survey data usually carries one:

  * GeoTIFF orthomosaics  - ModelPixelScaleTag (33550) + GeoKeyDirectory
                            (34735). Pixel size in CRS units; metres for a
                            projected CRS, degrees for a geographic one (then
                            converted at the tie-point latitude).
  * DJI-style drone JPEGs - XMP `drone-dji:RelativeAltitude` plus EXIF
                            FocalLengthIn35mmFilm. GSD is derived with the
                            35 mm-equivalent diagonal (43.27 mm), assuming a
                            nadir shot over flat ground at take-off height.
                            That assumption is reported, not hidden, and the
                            estimate is refused for an oblique gimbal pitch.

Everything returned here carries its `source` so the dashboard, the result
JSON and the oracle report can say where the number came from.
"""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass
from typing import Optional

from PIL import Image



# GeoTIFF tags / keys
_TAG_MODEL_PIXEL_SCALE = 33550
_TAG_MODEL_TIEPOINT = 33922
_TAG_GEO_KEY_DIRECTORY = 34735
_KEY_MODEL_TYPE = 1024          # 1 projected, 2 geographic
_KEY_PROJ_LINEAR_UNITS = 3076   # 9001 metre, 9002 foot, 9003 US survey foot
_LINEAR_UNIT_TO_M = {9001: 1.0, 9002: 0.3048, 9003: 1200.0 / 3937.0}

# EXIF
_EXIF_IFD = 0x8769
_TAG_FOCAL_35MM = 41989
_FULL_FRAME_DIAGONAL_MM = math.hypot(36.0, 24.0)

# A camera pitched more than this away from straight down is oblique: the
# scale changes across the frame and the model (trained on orthophotos)
# is outside its domain.
NADIR_TOLERANCE_DEG = 10.0

_XMP_FLOAT = r'\s*=\s*"([+-]?\d+(?:\.\d+)?)"'
_XMP_RELATIVE_ALTITUDE = re.compile(rb"(?:drone-dji:)?RelativeAltitude" + _XMP_FLOAT.encode())
_XMP_GIMBAL_PITCH = re.compile(rb"(?:drone-dji:)?GimbalPitchDegree" + _XMP_FLOAT.encode())


@dataclass
class GsdInfo:
    gsd_m: Optional[float]           # metres / pixel, None if not derivable
    source: str                      # "geotiff" | "flight_metadata"
    detail: str                      # human-readable provenance
    is_measured: bool                # survey georeferencing counts; an altitude estimate does not
    gimbal_pitch_deg: Optional[float] = None
    oblique: Optional[bool] = None

    def to_dict(self) -> dict:
        return asdict(self)


def _geo_keys(directory) -> dict:
    """GeoKeyDirectory is a flat SHORT array: 4-value header, then 4-tuples."""
    values = list(directory or ())
    if len(values) < 4:
        return {}
    keys = {}
    count = int(values[3])
    for i in range(count):
        entry = values[4 + 4 * i : 8 + 4 * i]
        if len(entry) < 4:
            break
        key_id, location, _count, value = (int(v) for v in entry)
        if location == 0:  # value stored inline
            keys[key_id] = value
    return keys


def _metres_per_degree(lat_deg: float):
    phi = math.radians(lat_deg)
    per_lat = 111132.954 - 559.822 * math.cos(2 * phi) + 1.175 * math.cos(4 * phi)
    per_lon = 111412.84 * math.cos(phi) - 93.5 * math.cos(3 * phi)
    return per_lat, per_lon


def gsd_from_geotiff(image: Image.Image) -> Optional[GsdInfo]:
    tags = getattr(image, "tag_v2", None)
    if not tags or _TAG_MODEL_PIXEL_SCALE not in tags:
        return None

    scale = tags.get(_TAG_MODEL_PIXEL_SCALE)
    try:
        sx, sy = float(scale[0]), float(scale[1])
    except (TypeError, IndexError, ValueError):
        return None
    if sx <= 0 or sy <= 0:
        return None

    keys = _geo_keys(tags.get(_TAG_GEO_KEY_DIRECTORY))
    model_type = keys.get(_KEY_MODEL_TYPE)

    if model_type == 2:  # geographic CRS: pixel size is in degrees
        tie = tags.get(_TAG_MODEL_TIEPOINT)
        try:
            lat = float(tie[4])
        except (TypeError, IndexError, ValueError):
            return None
        per_lat, per_lon = _metres_per_degree(lat)
        gx, gy = sx * per_lon, sy * per_lat
        detail = f"GeoTIFF pixel scale {sx:.3g}x{sy:.3g} deg at latitude {lat:.4f}"
    else:
        unit_key = keys.get(_KEY_PROJ_LINEAR_UNITS, 9001)
        factor = _LINEAR_UNIT_TO_M.get(unit_key)
        if factor is None:
            return None
        gx, gy = sx * factor, sy * factor
        detail = f"GeoTIFF pixel scale {sx:.4g}x{sy:.4g} (linear unit {unit_key})"

    gsd = math.sqrt(gx * gy)  # geometric mean; orthomosaic pixels are ~square
    if not (0.001 <= gsd <= 10.0):
        return None
    return GsdInfo(gsd_m=round(gsd, 6), source="geotiff", detail=detail, is_measured=True)


def _read_head(path: str, limit: int = 256 * 1024) -> bytes:
    with open(path, "rb") as handle:
        return handle.read(limit)


def gsd_from_flight_metadata(image: Image.Image, path: str) -> Optional[GsdInfo]:
    head = _read_head(path)
    altitude_match = _XMP_RELATIVE_ALTITUDE.search(head)
    pitch_match = _XMP_GIMBAL_PITCH.search(head)
    pitch = float(pitch_match.group(1)) if pitch_match else None
    oblique = None if pitch is None else abs(pitch + 90.0) > NADIR_TOLERANCE_DEG

    if altitude_match is None:
        if pitch is None:
            return None
        return GsdInfo(
            gsd_m=None,
            source="flight_metadata",
            detail="gimbal pitch found, no relative altitude",
            is_measured=False,
            gimbal_pitch_deg=pitch,
            oblique=oblique,
        )

    altitude = float(altitude_match.group(1))
    try:
        focal_35 = image.getexif().get_ifd(_EXIF_IFD).get(_TAG_FOCAL_35MM)
    except Exception:  # noqa: BLE001
        focal_35 = None

    width, height = image.size
    reason = None
    if not focal_35:
        reason = "no FocalLengthIn35mmFilm in EXIF"
    elif altitude <= 0:
        reason = f"relative altitude {altitude} m is not above take-off"
    elif oblique:
        reason = f"gimbal pitch {pitch:.1f} deg is not nadir"

    if reason:
        return GsdInfo(
            gsd_m=None,
            source="flight_metadata",
            detail=f"altitude {altitude} m found but GSD not derived: {reason}",
            is_measured=False,
            gimbal_pitch_deg=pitch,
            oblique=oblique,
        )

    gsd = altitude * _FULL_FRAME_DIAGONAL_MM / (float(focal_35) * math.hypot(width, height))
    if not (0.001 <= gsd <= 10.0):
        return None
    return GsdInfo(
        gsd_m=round(gsd, 6),
        source="flight_metadata",
        detail=(
            f"relative altitude {altitude} m, 35mm-equivalent focal length {focal_35} mm; "
            "assumes a nadir shot over flat ground at take-off height"
        ),
        is_measured=False,
        gimbal_pitch_deg=pitch,
        oblique=oblique,
    )


def read_image_gsd(path: str) -> Optional[GsdInfo]:
    """GSD carried by the file, or None. Never guesses from pixel content."""
    try:
        with Image.open(path) as image:
            info = gsd_from_geotiff(image)
            if info is not None:
                return info
            if image.format in ("JPEG", "MPO", "TIFF"):
                return gsd_from_flight_metadata(image, path)
    except Exception:  # noqa: BLE001
        return None
    return None
