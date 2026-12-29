"""Photos and aerial images: checking, storing, previews."""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Optional

from PIL import Image, ImageFile, ImageOps, UnidentifiedImageError

from ..config import IST, get_settings
from ..errors import AppError
from ..models import ClaimFile

ImageFile.LOAD_TRUNCATED_IMAGES = False
FORMATS = {"JPEG": ("jpg", "image/jpeg"), "MPO": ("jpg", "image/jpeg"), "PNG": ("png", "image/png"),
           "WEBP": ("webp", "image/webp"), "TIFF": ("tif", "image/tiff")}
PREVIEW_SIDE, THUMB_SIDE = 1600, 480
_decoding = threading.Semaphore(2)     # large images take memory, so only two at a time


@dataclass
class ImageInfo:
    extension: str
    media_type: str
    width: int
    height: int
    taken_at: Optional[dt.datetime]
    latitude: Optional[float]
    longitude: Optional[float]


def root() -> Path:
    return get_settings().files_dir


def absolute(relative: str) -> Path:
    path = (root() / relative).resolve()
    if not path.is_relative_to(root().resolve()):
        raise AppError(400, "bad_path", "Wrong file path.")
    return path


def variant_path(file_id: uuid.UUID, variant: str) -> Path:
    return root() / "previews" / f"{file_id}-{variant}.jpg"


def scan_dir(scan_id: uuid.UUID) -> str:
    return f"scans/{scan_id}"


def _exif(image: Image.Image) -> tuple[Optional[dt.datetime], Optional[float], Optional[float]]:
    """When and where the camera says the picture was taken. Missing or odd values are ignored."""
    taken = lat = lon = None
    try:
        exif = image.getexif()
        details = exif.get_ifd(0x8769)
        stamp = details.get(0x9003) or exif.get(0x0132)
        if stamp:
            taken = dt.datetime.strptime(str(stamp).strip("\x00 "), "%Y:%m:%d %H:%M:%S")
            offset = str(details.get(0x9011) or "").strip("\x00 ")
            try:
                zone = dt.datetime.strptime(offset, "%z").tzinfo if offset else IST
            except ValueError:
                zone = IST
            taken = taken.replace(tzinfo=zone).astimezone(dt.timezone.utc)
    except Exception:  # noqa: BLE001 - camera data is optional
        taken = None
    try:
        gps = image.getexif().get_ifd(0x8825)

        def degrees(value, ref, negative):
            d, m, s = (float(v) for v in value)
            result = d + m / 60 + s / 3600
            return -result if str(ref).upper().startswith(negative) else result

        if gps.get(2) and gps.get(4):
            lat, lon = degrees(gps[2], gps.get(1, "N"), "S"), degrees(gps[4], gps.get(3, "E"), "W")
            if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
                lat = lon = None
    except Exception:  # noqa: BLE001
        lat = lon = None
    return taken, lat, lon


def inspect_image(path: Path, kind: str, file_id: uuid.UUID) -> ImageInfo:
    """Really decode the image (a wrong or cut-off file fails here) and write the previews."""
    s = get_settings()
    limit = (s.max_photo_megapixels if kind == "photo" else s.max_aerial_megapixels) * 1_000_000
    unreadable = AppError(422, "unreadable_image", "This file cannot be opened as an image. It may be damaged. Please choose another one.")
    try:
        with _decoding, Image.open(path) as image:
            if image.format not in FORMATS:
                raise AppError(422, "wrong_file_type", "Please choose a JPG, PNG, WEBP or TIFF image.")
            extension, media_type = FORMATS[image.format]
            width, height = image.size
            if width * height > limit:
                raise AppError(422, "image_too_large", f"This image has too many pixels. The limit is {limit // 1_000_000} megapixels.")
            if min(width, height) < 64:
                raise AppError(422, "image_too_small", "This image is too small to be useful. Please choose a larger one.")
            if kind == "aerial" and (image.mode not in ("RGB", "RGBA", "P") or min(width, height) < 256):
                raise AppError(422, "wrong_aerial_image",
                               "The aerial image must be an ordinary 3-band picture of at least 256 pixels (8-bit JPG, PNG or TIFF).")
            taken, lat, lon = _exif(image)
            if image.format in ("JPEG", "MPO"):
                image.draft("RGB", (PREVIEW_SIDE, PREVIEW_SIDE))      # decodes at reduced size, saves memory
            upright = ImageOps.exif_transpose(image)
            if upright.mode in ("RGBA", "LA", "P", "PA"):
                rgba = upright.convert("RGBA")
                upright = Image.new("RGB", rgba.size, (225, 229, 224))
                upright.paste(rgba, mask=rgba.getchannel("A"))
            preview = upright.convert("RGB")
            preview.thumbnail((PREVIEW_SIDE, PREVIEW_SIDE), Image.LANCZOS)
            target = variant_path(file_id, "preview")
            target.parent.mkdir(parents=True, exist_ok=True)
            preview.save(target, quality=84, optimize=True)           # saved without camera data
            preview.thumbnail((THUMB_SIDE, THUMB_SIDE), Image.LANCZOS)
            preview.save(variant_path(file_id, "thumb"), quality=78, optimize=True)
    except AppError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, SyntaxError, EOFError) as exc:
        raise unreadable from exc
    return ImageInfo(extension, media_type, width, height, taken, lat, lon)


def store_upload(source: BinaryIO, kind: str, image_type: Optional[str], user_id: uuid.UUID,
                 client_key: Optional[uuid.UUID]) -> ClaimFile:
    """Save an upload. Nothing is left behind if the file is refused."""
    s = get_settings()
    limit_mb = s.max_photo_mb if kind == "photo" else s.max_aerial_mb
    file_id = uuid.uuid4()
    temp = root() / "incoming" / str(file_id)
    temp.parent.mkdir(parents=True, exist_ok=True)
    digest, size = hashlib.sha256(), 0
    try:
        with open(temp, "wb") as out:
            while chunk := source.read(1 << 20):
                size += len(chunk)
                if size > limit_mb * 1024 * 1024:
                    raise AppError(413, "file_too_large", f"This file is too large. The limit is {limit_mb} MB.")
                digest.update(chunk)
                out.write(chunk)
        if size == 0:
            raise AppError(422, "empty_file", "This file is empty. Please choose another one.")
        info = inspect_image(temp, kind, file_id)
        relative = f"originals/{file_id}.{info.extension}"
        final = root() / relative
        final.parent.mkdir(parents=True, exist_ok=True)
        os.replace(temp, final)
    except BaseException:
        temp.unlink(missing_ok=True)
        for variant in ("preview", "thumb"):
            variant_path(file_id, variant).unlink(missing_ok=True)
        raise
    return ClaimFile(
        id=file_id, uploaded_by=user_id, kind=kind, image_type=image_type, path=relative, sha256=digest.hexdigest(),
        size=size, media_type=info.media_type, width=info.width, height=info.height, taken_at=info.taken_at,
        latitude=info.latitude, longitude=info.longitude, client_key=client_key,
    )


def shown_path(file: ClaimFile, variant: str) -> Path:
    return absolute(file.path) if variant == "original" else variant_path(file.source_id or file.id, variant)


def remove_from_disk(file: ClaimFile) -> None:
    absolute(file.path).unlink(missing_ok=True)
    for variant in ("preview", "thumb"):
        variant_path(file.id, variant).unlink(missing_ok=True)
