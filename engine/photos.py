"""Decode a bounded single image and keep only its pixels and minimal audit metadata."""

from __future__ import annotations

import hashlib
import re
from io import BytesIO
from urllib.parse import urlsplit

from PIL import Image, ImageOps, UnidentifiedImageError

PHOTO_LIMIT = 8 * 1024 * 1024
FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}


def clean_image(body: bytes, declared: str = "") -> tuple[bytes, dict]:
    if not body or len(body) > PHOTO_LIMIT:
        raise ValueError("Choose one photo no larger than 8 MiB.")
    try:
        with Image.open(BytesIO(body), formats=tuple(FORMATS)) as image:
            original = image.format
            if original not in FORMATS or declared and FORMATS[original] != declared:
                raise ValueError("Choose a JPEG, PNG or WebP with a matching file type.")
            if image.width * image.height > 12_000_000:
                raise ValueError("The photo exceeds 12 million pixels.")
            if getattr(image, "is_animated", False):
                raise ValueError("Choose a single-frame photo.")
            exif_present = bool(image.getexif())
            oriented = ImageOps.exif_transpose(image)
            try:
                oriented.thumbnail((1536, 1536), Image.Resampling.LANCZOS)
                # Start with an empty image so ancillary chunks, colorspace profiles and
                # EXIF are never copied by the encoder.
                with Image.new("RGBA", oriented.size) as pixels:
                    pixels.paste(oriented.convert("RGBA"))
                    output = BytesIO()
                    pixels.save(output, "PNG")
                    clean = output.getvalue()
                    return clean, {
                        "original_format": original, "stored_format": "PNG",
                        "width": pixels.width, "height": pixels.height,
                        "input_had_exif": exif_present, "sha256": hashlib.sha256(clean).hexdigest(),
                    }
            finally:
                oriented.close()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError, OverflowError):
        raise ValueError("The file could not be decoded as a supported single-frame photo.") from None


def avatar_endpoint(provider: str, value: str) -> str | None:
    url = urlsplit(value)
    if url.scheme != "https" or url.netloc != url.hostname:
        return None
    if provider == "GitHub public profiles" and url.hostname == "avatars.githubusercontent.com":
        if re.fullmatch(r"/u/[0-9]+", url.path):
            return f"https://{url.hostname}{url.path}?s=512"
    if provider == "Gravatar" and url.hostname in {"gravatar.com", "www.gravatar.com", "secure.gravatar.com"}:
        if re.fullmatch(r"/avatar/(?:[a-fA-F0-9]{32}|[a-fA-F0-9]{64})", url.path):
            return f"https://{url.hostname}{url.path}?s=512&d=404"
    return None
