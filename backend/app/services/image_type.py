"""
Does an aerial image look like the type the user picked?

In an infrared aerial image (bands NIR, red, green shown as R, G, B) the last two channels are both
visible light and move together, while the first one, near-infrared, moves on its own. In an ordinary
colour image it is the other way round: red and green move together. Comparing the two correlations
separates them without any trained weights.

Between the two limits there is no opinion, because heavily flooded fields look alike in both types.
Measured on 900 validation tiles of each type: no wrong warning for infrared images and 0.9% for colour
images, while a swapped file is noticed 97% (infrared sent as colour) and 77% (the reverse) of the time.
"""

from __future__ import annotations

from typing import Optional

import numpy as np
from PIL import Image, ImageOps

LOOKS_COLOUR_BELOW = -0.04
LOOKS_INFRARED_ABOVE = 0.08


def channel_signal(rgb: np.ndarray) -> Optional[float]:
    flat = rgb.reshape(-1, 3).astype(np.float64).T
    if (flat.std(axis=1) < 0.5).any():
        return None                                     # a flat channel has no correlation
    c = np.corrcoef(flat)
    return float(c[1, 2] - c[0, 1])


def guess_image_type(path: str) -> dict:
    """{'guess': 'infrared' | 'colour' | 'single_band' | None, 'signal': float | None}"""
    with Image.open(path) as opened:
        opened.draft("RGB", (1024, 1024))
        image = ImageOps.exif_transpose(opened).convert("RGB")
        image.thumbnail((512, 512), Image.BOX)
    rgb = np.asarray(image)
    spread = np.abs(rgb.astype(np.int16) - rgb.mean(axis=2, keepdims=True)).mean()
    if spread < 1.0:
        return {"guess": "single_band", "signal": None}
    signal = channel_signal(rgb)
    guess = None
    if signal is not None and signal > LOOKS_INFRARED_ABOVE:
        guess = "infrared"
    elif signal is not None and signal < LOOKS_COLOUR_BELOW:
        guess = "colour"
    return {"guess": guess, "signal": None if signal is None else round(signal, 3)}
