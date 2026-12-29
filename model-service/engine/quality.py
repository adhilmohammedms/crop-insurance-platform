"""
How far one flood result can be trusted.

Nobody knows the true answer when a claim is made, so accuracy cannot be measured here. What can be
measured is how much the number depends on things that should not matter, and whether the image looks
like the ones the model learned from. The notes are advice for the officer; they never change the
flood figure. The thresholds are review rules of thumb, not accuracy claims.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

VIEW_SPREAD_POINTS = 5.0
LOW_CONFIDENCE_FRACTION = 0.10
MOSTLY_OUTSIDE_FRACTION = 0.60


def build_quality_report(seg, gsd_source: Optional[str], oblique: Optional[bool], resolution_m: Optional[float]) -> Dict[str, Any]:
    flags: List[Dict[str, str]] = []

    def flag(code: str, severity: str, message: str) -> None:
        flags.append({"code": code, "severity": severity, "message": message})

    flood = seg.flood_percentage or 0.0
    values = list(seg.view_flood_percentages) + [flood]
    low, high = min(values), max(values)
    target = f"{resolution_m * 100:.0f} cm per pixel" if resolution_m else "its training resolution"

    if seg.flood_percentage is None:
        flag("no_crop_found", "review", "The model found no crop in this image, so there is no flood percentage.")
    if gsd_source is None:
        flag("scale_unverified", "review",
             f"The file does not say how much ground one pixel covers. The model expects {target}; "
             "at another scale the result can be wrong.")
    elif not seg.scale_matched:
        flag("scale_not_matched", "review", f"The image is too large to bring to {target}, so it was analysed at a coarser scale.")
    if oblique:
        flag("oblique", "review", "The camera was tilted. The model learned from images taken straight down.")
    if len(seg.view_flood_percentages) > 1 and high - low > VIEW_SPREAD_POINTS:
        flag("unstable", "review",
             f"The result moves between {low:.1f}% and {high:.1f}% when the same image is only rotated or mirrored.")
    if seg.low_confidence_fraction > LOW_CONFIDENCE_FRACTION:
        flag("low_confidence", "review", f"The model was unsure about {seg.low_confidence_fraction * 100:.0f}% of the image.")
    pixels = max(1, seg.width * seg.height)
    if not seg.outline_applied and seg.flood_percentage is not None and seg.outside_pixels / pixels > MOSTLY_OUTSIDE_FRACTION:
        flag("mostly_outside", "review", f"{seg.outside_pixels / pixels * 100:.0f}% of the image was seen as outside the field.")
    if not seg.outline_applied:
        flag("no_outline", "info", "No field outline was given, so neighbouring fields in the image are counted too.")
    if max(seg.working_width, seg.working_height) < seg.tile_size:
        flag("small_image", "info", "The image is small, so the model sees less of the surroundings than it was trained with.")

    return {
        "review_recommended": any(f["severity"] == "review" for f in flags),
        "flags": flags,
        "flood_percentage_range": [round(low, 2), round(high, 2)],
        "mean_confidence": seg.mean_confidence,
        "low_confidence_fraction": seg.low_confidence_fraction,
    }
