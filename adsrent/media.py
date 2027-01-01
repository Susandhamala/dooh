"""Ad pictures: nothing a visitor uploads is ever stored or shown as it came."""

import hashlib
import io
import warnings

from flask import current_app
from PIL import Image, ImageOps

from .security import on

MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 40_000_000


class BadPicture(ValueError):
    pass


def opened(data: bytes) -> Image.Image:
    if not data or len(data) > MAX_BYTES:
        raise BadPicture("Choose a picture of up to 8 MB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            picture = Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP"))
            if picture.width * picture.height > MAX_PIXELS:
                raise BadPicture("That picture is too large. Use 40 megapixels or less.")
            picture.load()
    except BadPicture:
        raise
    except Exception as error:
        raise BadPicture("That file isn't a JPEG, PNG or WebP picture.") from error
    return picture


def store(data: bytes, width: int, height: int, fill: bool = False) -> str:
    """Save an ad picture sized for its board; returns the SHA-256 that names the file. `fill` cuts the edges
    instead of adding bars."""
    picture = opened(data)
    if on("reencode"):
        picture = ImageOps.exif_transpose(picture).convert("RGB")
        size = (width, height)
        picture = ImageOps.fit(picture, size) if fill else ImageOps.pad(picture, size, color=(16, 18, 30))
        clean = io.BytesIO()
        picture.save(clean, "JPEG", quality=88)
        data = clean.getvalue()

    digest = hashlib.sha256(data).hexdigest()
    path(digest).write_bytes(data)
    return digest


def keep_upload(data: bytes, uid: str) -> tuple[int, int]:
    """Keep a picture that came through the API until it is booked. It is written again too, never kept as it came."""
    picture = ImageOps.exif_transpose(opened(data)).convert("RGB")
    picture.thumbnail((3840, 3840))
    picture.save(upload_path(uid), "JPEG", quality=95)
    return picture.size


def upload_path(uid: str):
    folder = current_app.config["DATA"] / "uploads"
    folder.mkdir(exist_ok=True, mode=0o700)
    return folder / f"{uid}.jpg"


def path(digest: str):
    return current_app.config["DATA"] / "media" / f"{digest}.jpg"
