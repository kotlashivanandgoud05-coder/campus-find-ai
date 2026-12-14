"""Safe image handling: validate, strip metadata, downscale, store.

Re-encoding every upload as a small JPEG removes EXIF/GPS data, neutralises
polyglot files and keeps both storage and Gemini token usage low.
"""
from __future__ import annotations

import io
import os
import re
import uuid

from PIL import Image, ImageOps, UnidentifiedImageError

import config

Image.MAX_IMAGE_PIXELS = 20_000_000  # decompression-bomb guard

_NAME_RE = re.compile(r"^[a-f0-9]{32}\.jpg$")


class ImageError(ValueError):
    """Raised for any invalid upload."""


def process_upload(data: bytes, content_type: str | None) -> bytes:
    """Validate an upload and return a sanitised, downscaled JPEG."""
    if content_type not in config.ALLOWED_MIME:
        raise ImageError("Only JPEG, PNG or WebP images are allowed.")
    if not data:
        raise ImageError("The image is empty.")
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise ImageError("The image is larger than 2 MB.")
    try:
        with Image.open(io.BytesIO(data)) as probe:
            if probe.format not in {"JPEG", "PNG", "WEBP"}:
                raise ImageError("Unsupported image format.")
            probe.verify()
        with Image.open(io.BytesIO(data)) as img:
            img = ImageOps.exif_transpose(img).convert("RGB")
            img.thumbnail((config.MAX_IMAGE_SIDE, config.MAX_IMAGE_SIDE))
            out = io.BytesIO()
            img.save(out, "JPEG", quality=80, optimize=True)
            return out.getvalue()
    except ImageError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError) as exc:
        raise ImageError("The file is not a valid image.") from exc


def save_image(jpeg: bytes) -> str:
    """Store a sanitised JPEG under an unguessable name and return the name."""
    os.makedirs(config.upload_dir(), exist_ok=True)
    name = f"{uuid.uuid4().hex}.jpg"
    with open(os.path.join(config.upload_dir(), name), "wb") as fh:
        fh.write(jpeg)
    return name


def image_path(name: str) -> str | None:
    """Resolve a stored image name to a path; None if invalid or missing."""
    if not _NAME_RE.fullmatch(name or ""):
        return None
    path = os.path.join(config.upload_dir(), name)
    return path if os.path.isfile(path) else None


def load_image(name: str | None) -> bytes | None:
    """Read a stored image's bytes, or None."""
    path = image_path(name or "")
    if not path:
        return None
    with open(path, "rb") as fh:
        return fh.read()
