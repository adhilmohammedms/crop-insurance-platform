"""Photos and aerial images: checking, storing, previews."""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import shutil
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Optional

from PIL import Image, ImageFile, ImageOps, UnidentifiedImageError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import hashes
from ..config import IST, get_settings
from ..errors import AppError
from ..models import ClaimFile, Scan
from .image_type import guess_image_type

ImageFile.LOAD_TRUNCATED_IMAGES = False
FORMATS = {"JPEG": ("jpg", "image/jpeg"), "MPO": ("jpg", "image/jpeg"), "PNG": ("png", "image/png"),
           "WEBP": ("webp", "image/webp"), "TIFF": ("tif", "image/tiff")}
PREVIEW_SIDE, THUMB_SIDE = 1600, 480
_decoding = threading.Semaphore(1)     # large images take a lot of memory, so one at a time
PHONES = ("apple", "samsung", "xiaomi", "redmi", "poco", "vivo", "oppo", "realme", "oneplus", "google", "motorola", "huawei", "honor",
          "nokia", "hmd", "nothing", "tecno", "infinix", "itel", "lava", "micromax", "iqoo", "asus", "lge", "lg electronics")
MB = 1024 * 1024


@dataclass
class ImageInfo:
    extension: str
    media_type: str
    width: int
    height: int
    taken_at: Optional[dt.datetime]
    latitude: Optional[float]
    longitude: Optional[float]
    looks_like: Optional[str]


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


def _taken_with_a_phone(image: Image.Image) -> bool:
    maker = str(image.getexif().get(0x010F) or "").strip("\x00 ").lower()
    return maker.startswith(PHONES)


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
    unreadable = AppError(422, "unreadable_image", "This file cannot be opened as an image. It may be damaged. Please choose another one.")
    try:
        with _decoding, Image.open(path) as image:
            if image.format not in FORMATS:
                raise AppError(422, "wrong_file_type", "Please choose a JPG, PNG, WEBP or TIFF image.")
            extension, media_type = FORMATS[image.format]
            jpeg = extension == "jpg"
            # a JPG can be opened at a smaller size directly; every other format needs its full size in memory
            limit = (s.max_aerial_megapixels if kind == "aerial" else s.max_photo_megapixels if jpeg else s.max_other_photo_megapixels) * 1_000_000
            width, height = image.size
            if width * height > limit:
                raise AppError(422, "image_too_large", f"This image has too many pixels. The limit is {limit // 1_000_000} megapixels.")
            if min(width, height) < 64:
                raise AppError(422, "image_too_small", "This image is too small to be useful. Please choose a larger one.")
            if kind == "aerial" and (image.mode not in ("RGB", "RGBA", "P") or min(width, height) < 256):
                raise AppError(422, "wrong_aerial_image",
                               "The aerial image must be an ordinary 3-band picture of at least 256 pixels (8-bit JPG, PNG or TIFF).")
            if kind == "aerial" and _taken_with_a_phone(image):
                raise AppError(422, "phone_photo", "This picture was taken with a phone. Please add it to the photos of the damage. "
                               "Only pictures from a drone or an aircraft can be measured.")
            taken, lat, lon = _exif(image)
            if image.getexif().get(0x0112) in (5, 6, 7, 8):          # the camera was held sideways
                width, height = height, width
            if jpeg:
                image.draft("RGB", (PREVIEW_SIDE, PREVIEW_SIDE))
            preview = _small(image)
            target = variant_path(file_id, "preview")
            target.parent.mkdir(parents=True, exist_ok=True)
            preview.save(target, quality=84, optimize=True)           # saved without camera data
            preview.thumbnail((THUMB_SIDE, THUMB_SIDE), Image.LANCZOS)
            preview.save(variant_path(file_id, "thumb"), quality=78, optimize=True)
    except AppError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, SyntaxError, EOFError) as exc:
        raise unreadable from exc
    looks_like = guess_image_type(str(target))["guess"] if kind == "aerial" else None
    return ImageInfo(extension, media_type, width, height, taken, lat, lon, looks_like)


def _small(image: Image.Image) -> Image.Image:
    """An upright RGB copy of at most PREVIEW_SIDE. Shrinks first and converts afterwards, to use little memory."""
    if image.mode in ("P", "PA"):
        image = image.convert("RGBA")
    elif image.mode not in ("RGB", "RGBA", "L", "LA", "CMYK"):
        image = image.convert("RGB")
    else:
        image.load()
    if max(image.size) > PREVIEW_SIDE:
        step = max(1, max(image.size) // (PREVIEW_SIDE * 2))
        if step > 1:
            image = _reduce(image, step)
        image.thumbnail((PREVIEW_SIDE, PREVIEW_SIDE), Image.LANCZOS)
    image = ImageOps.exif_transpose(image)
    if image.mode in ("RGBA", "LA"):
        rgba = image.convert("RGBA")
        image = Image.new("RGB", rgba.size, (225, 229, 224))
        image.paste(rgba, mask=rgba.getchannel("A"))
    return image.convert("RGB")


def _reduce(image: Image.Image, step: int) -> Image.Image:
    """Like image.reduce(), band of rows by band of rows, because Pillow copies images with transparency first."""
    held = image.getexif().get(0x0112)
    if image.mode not in ("RGBA", "LA"):
        small = image.reduce(step)
    else:
        rows, width = step * 256, image.width
        small = Image.new(image.mode, (-(-width // step), -(-image.height // step)))
        for top in range(0, image.height, rows):
            small.paste(image.crop((0, top, width, min(image.height, top + rows))).reduce(step), (0, top // step))
    exif = Image.Exif()
    if held in range(2, 9):
        exif[0x0112] = held                        # how the camera was held, used by exif_transpose afterwards
    small.info["exif"] = exif.tobytes()
    return small


def check_space(db: Session, user_id: uuid.UUID) -> None:
    """Stops one person, or everybody together, from filling the disk of the server."""
    s = get_settings()
    root().mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(root()).free < s.min_free_disk_mb * MB:
        raise AppError(503, "storage_full", "The server has no space for more pictures right now. Your claim is safe on this phone. Please try again later.")
    sizes = db.scalars(select(ClaimFile.size).where(ClaimFile.uploaded_by == user_id, ClaimFile.claim_id.is_(None))).all()
    if len(sizes) >= s.max_open_uploads or sum(sizes) > s.max_open_upload_mb * MB:
        raise AppError(429, "too_many_files", "You have too many unsent photos. Please send or remove some first.")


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
        latitude=info.latitude, longitude=info.longitude, client_key=client_key, looks_like=info.looks_like,
        shown_sha256=hashes.sha256_file(variant_path(file_id, "preview"), variant_path(file_id, "thumb")),
    )


def shown_path(file: ClaimFile, variant: str) -> Path:
    return absolute(file.path) if variant == "original" else variant_path(file.source_id or file.id, variant)


def remove_from_disk(file: ClaimFile) -> None:
    absolute(file.path).unlink(missing_ok=True)
    for variant in ("preview", "thumb"):
        variant_path(file.id, variant).unlink(missing_ok=True)


def remove_scan_folder(scan_id: uuid.UUID) -> None:
    shutil.rmtree(absolute(scan_dir(scan_id)), ignore_errors=True)


def delete_file(db: Session, file: ClaimFile) -> None:
    """A picture that belongs to no claim, with its flood checks. The rows go first, so nothing points to a missing file."""
    scans = db.scalars(select(Scan.id).where(Scan.file_id == file.id)).all()
    db.execute(delete(Scan).where(Scan.file_id == file.id))
    db.delete(file)
    db.commit()
    remove_from_disk(file)
    for scan_id in scans:
        remove_scan_folder(scan_id)
