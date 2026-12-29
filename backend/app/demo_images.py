"""
Draws the pictures used by the demo claims. They are computer-made, so nobody's field, face or
licence is involved. The aerial ones go through the real flood model like any other upload.
"""

from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


def clouds(rng: np.random.Generator, height: int, width: int, cell: int, octaves: int = 5) -> np.ndarray:
    """Smooth random texture between 0 and 1."""
    total, weight = np.zeros((height, width), np.float32), 0.0
    for octave in range(octaves):
        step = max(2, cell >> octave)
        grid = rng.random((height // step + 3, width // step + 3)).astype(np.float32)
        layer = Image.fromarray(grid).resize(((width // step + 3) * step, (height // step + 3) * step), Image.BICUBIC)
        total += np.asarray(layer)[:height, :width] * 0.55**octave
        weight += 0.55**octave
    total /= weight
    return (total - total.min()) / (np.ptp(total) + 1e-6)


def aerial(kind: str, flood_share: float, seed: int, size: int = 1024) -> tuple[Image.Image, float]:
    """A field from above at about 10 cm per pixel. Returns the picture and the flooded share that was drawn."""
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:size, 0:size].astype(np.float32)
    angle = rng.uniform(-0.12, 0.12)
    across = x * np.cos(angle) + y * np.sin(angle)

    vigour = 0.62 + 0.24 * (clouds(rng, size, size, 256) - 0.5) + 0.10 * (clouds(rng, size, size, 24, 3) - 0.5)
    vigour += 0.045 * np.sin(across * 2 * np.pi / 7.5) + rng.normal(0, 0.030, (size, size))
    vigour -= 0.10 * (np.abs((across % 180) - 90) < 2.5)                 # wheel tracks

    low = clouds(rng, size, size, 384, 6)
    level = np.quantile(low, flood_share)
    depth = np.clip((level - low) / 0.10, 0, 1)
    depth = np.asarray(Image.fromarray((depth * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(2))) / np.float32(255)
    wet_edge = np.clip((level + 0.06 - low) / 0.06, 0, 1) * (1 - depth)
    vigour = vigour * (1 - 0.35 * wet_edge)

    if kind == "infrared":                                                # near-infrared, red, green
        crop = np.stack([0.42 + 0.62 * vigour, 0.62 - 0.45 * vigour, 0.60 - 0.36 * vigour], -1)
        water = np.stack([np.full_like(x, 0.13), np.full_like(x, 0.33), np.full_like(x, 0.38)], -1)
    else:                                                                 # red, green, blue
        shade = (vigour - 0.62)[..., None] * 2
        crop = np.array([0.27, 0.40, 0.34]) + shade * np.array([0.30, 0.40, 0.33])
        water = np.zeros((size, size, 3)) + np.array([0.42, 0.56, 0.50])  # shallow water reflects the sky
    ripple = 0.03 * (clouds(rng, size, size, 48, 3) - 0.5)[..., None]
    picture = crop * (1 - depth[..., None]) + (water + ripple) * depth[..., None]
    picture += rng.normal(0, 0.012, (size, size, 1)) + rng.normal(0, 0.006, (size, size, 3))
    image = Image.fromarray((np.clip(picture, 0, 1) * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.6))
    return image, float((depth > 0.5).mean() * 100)


# ---------------------------------------------------------------- pictures from the ground

SKY = {"flood": ((116, 130, 142), (196, 203, 205)), "drought": ((92, 150, 205), (226, 222, 204)),
       "storm": ((70, 82, 98), (168, 172, 170)), "pest": ((120, 168, 208), (214, 226, 226))}


def ground_photo(scene: str, seed: int, width: int = 1280, height: int = 960) -> Image.Image:
    """A simple view across a damaged field, as if taken with a phone."""
    rng = np.random.default_rng(seed)
    horizon = int(height * rng.uniform(0.34, 0.42))
    picture = np.zeros((height, width, 3), np.float32)

    top, bottom = (np.array(c, np.float32) for c in SKY[scene])
    ramp = np.linspace(0, 1, horizon)[:, None, None]
    cloud = clouds(rng, horizon, width, 320, 6)[..., None]
    picture[:horizon] = top * (1 - ramp) + bottom * ramp + (cloud - 0.45) * (70 if scene != "drought" else 26)

    # the ground, seen in perspective
    rows = np.arange(height - horizon)[:, None] + 1.0
    depth = (height - horizon) / rows
    across = (np.arange(width)[None, :] - width / 2) * depth / 260
    far = depth * 3.0
    texture = clouds(rng, 512, 512, 64, 5)
    fold = lambda v: np.abs(v.astype(int) % 1022 - 511)  # noqa: E731 - mirrored, so the texture has no seams
    look = lambda sx, sy: texture[fold(far * sy), fold(across * sx + 5000)]  # noqa: E731
    coarse, fine = look(40, 16), look(160, 60)
    soil = {"flood": (96, 88, 66), "drought": (186, 152, 108), "storm": (88, 86, 58), "pest": (108, 92, 62)}[scene]
    ground = np.array(soil, np.float32) * (0.72 + 0.34 * coarse + 0.24 * fine)[..., None]
    if scene == "flood":
        mirror = picture[:horizon][::-1]
        mirror = np.repeat(mirror, 3, axis=0)[: height - horizon]
        mirror = np.pad(mirror, ((0, height - horizon - mirror.shape[0]), (0, 0), (0, 0)), mode="edge")
        ripple = np.sin(far * 9 + coarse * 7)[..., None] * 7
        water = 0.62 * mirror + np.array([44, 40, 28]) + ripple
        wet = np.clip((coarse - 0.24) * 9, 0, 1)[..., None]
        ground = ground * 0.72 * (1 - wet) + water * wet
    if scene == "drought":
        cell_x, cell_y = across * 2.6 + coarse * 1.2, far * 1.5 + fine * 0.9
        crack = np.minimum(np.abs(cell_x % 1 - 0.5), np.abs((cell_y + np.floor(cell_x) * 0.5) % 1 - 0.5))
        ground *= np.clip(0.42 + crack * 9, 0.42, 1)[..., None]
    picture[horizon:] = ground

    image = Image.fromarray(np.clip(picture, 0, 255).astype(np.uint8))
    draw = ImageDraw.Draw(image)
    for _ in range(170):                                                  # trees on the horizon
        cx, r = rng.uniform(0, width), rng.uniform(8, 30)
        g = int(rng.uniform(44, 74))
        draw.ellipse([cx - r * 1.4, horizon - r * 1.25, cx + r * 1.4, horizon + 5], fill=(g - 14, g + 8, g - 12))
    image = image.filter(ImageFilter.GaussianBlur(1.6))
    draw = ImageDraw.Draw(image)

    leaf = {"flood": (92, 126, 58), "drought": (172, 148, 84), "storm": (112, 124, 60), "pest": (98, 134, 54)}[scene]
    for distance in np.geomspace(17, 1.15, 34):                           # plants, from far to near
        ground_y = horizon + (height - horizon) / distance
        size = 330 / distance
        gap = 0.62 if scene != "drought" else 0.95
        for lane in np.arange(-0.7 * distance - 2, 0.7 * distance + 2, gap):
            if rng.random() < {"flood": 0.34, "drought": 0.30, "storm": 0.10, "pest": 0.06}[scene]:
                continue
            px = width / 2 + (lane + rng.normal(0, 0.09)) * 260 * 1.6 / distance
            if not -size < px < width + size:
                continue
            haze = np.clip(1.12 - distance / 22, 0.45, 1)
            for _ in range(int(rng.integers(5, 10))):
                lean = rng.normal(0, 0.34) + (rng.uniform(0.75, 1.25) if scene == "storm" else 0)
                tall = size * rng.uniform(0.42, 0.95) * (0.55 if scene in ("flood", "drought") else 0.62 if scene == "storm" else 1)
                tone = rng.uniform(0.62, 1.16) * haze + (1 - haze) * 0.9
                colour = tuple(int(np.clip(c * tone, 0, 255)) for c in leaf)
                if scene == "pest" and rng.random() < 0.42:
                    colour = tuple(int(c * tone) for c in (158, 122, 58))
                middle = (px + lean * tall * 0.35, ground_y - tall * 0.62)
                end = (px + lean * tall, ground_y - tall * (0.95 if abs(lean) < 0.7 else 0.42))
                draw.line([(px, ground_y), middle, end], fill=colour, width=max(1, int(size / 46)), joint="curve")
    image = image.filter(ImageFilter.GaussianBlur(0.7))
    yy, xx = np.mgrid[-1:1:height * 1j, -1:1:width * 1j]
    shade = 1 - 0.20 * (xx**2 + yy**2)[..., None]
    out = np.asarray(image, np.float32) * shade + rng.normal(0, 3.2, (height, width, 1))
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))


def as_jpeg(image: Image.Image, taken=None, place: tuple[float, float] | None = None) -> bytes:
    """With the date and place a phone would add."""
    exif = Image.Exif()
    if taken is not None:
        exif[0x8769] = {0x9003: taken.strftime("%Y:%m:%d %H:%M:%S"), 0x9011: "+05:30"}
    if place is not None:
        def parts(value: float):
            value = abs(value)
            return (float(int(value)), float(int(value * 60 % 60)), round(value * 3600 % 60, 2))
        exif[0x8825] = {1: "N" if place[0] >= 0 else "S", 2: parts(place[0]), 3: "E" if place[1] >= 0 else "W", 4: parts(place[1])}
    out = io.BytesIO()
    image.save(out, "JPEG", quality=88, exif=exif)
    return out.getvalue()
