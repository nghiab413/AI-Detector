"""Pure Pillow image sanitization (magic bytes, polyglot guard, EXIF/XMP/GPS strip -> WebP)."""

import io
import re
import warnings
from typing import Final

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_IMAGE_PIXELS: Final[int] = 25_000_000

_POLYGLOT_REGEX: Final[re.Pattern[bytes]] = re.compile(
    rb"<svg[\s/>]|<!doctype\s+html|<html[\s>]|<script[\s>]|<\?xml|<\?php|%pdf-|javascript:",
    re.IGNORECASE,
)


def detect_safe_image_format(raw_bytes: bytes) -> str | None:
    """Detect JPEG, PNG, or WEBP purely from magic byte signatures."""
    if raw_bytes[:3] == b"\xff\xd8\xff":
        return "JPEG"
    if raw_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        return "PNG"
    if len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        return "WEBP"
    return None


def sanitize_image_bytes(
    raw_bytes: bytes,
    *,
    max_bytes: int,
    max_dim: int,
    max_pixels: int = MAX_IMAGE_PIXELS,
) -> bytes:
    """Validate magic bytes, block SVG/polyglots/pixel-floods, strip metadata, and emit WebP."""
    if len(raw_bytes) < 12 or len(raw_bytes) > max_bytes:
        raise ValueError("invalid_size")

    expected_format = detect_safe_image_format(raw_bytes)
    if expected_format is None:
        raise ValueError("unsupported_magic_bytes")

    if b"PK\x03\x04" in raw_bytes or _POLYGLOT_REGEX.search(raw_bytes) is not None:
        raise ValueError("polyglot_or_script_payload")

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw_bytes)) as img:
                if (img.format or "").upper() != expected_format:
                    raise ValueError("format_mismatch")
                width, height = img.size
                if width < 1 or height < 1 or (width * height) > max_pixels:
                    raise ValueError("pixel_limit_exceeded")
                img.load()

                transposed = ImageOps.exif_transpose(img)
                has_alpha = transposed.mode in ("RGBA", "LA", "PA") or (
                    transposed.mode == "P" and "transparency" in transposed.info
                )
                target_mode = "RGBA" if has_alpha else "RGB"
                converted = transposed.convert(target_mode)
                converted.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

                # Rebuild pixel-only buffer to remove EXIF, GPS, XMP, ICC, and text comments.
                clean = Image.frombytes(target_mode, converted.size, converted.tobytes())
                out = io.BytesIO()
                clean.save(out, format="WEBP", quality=85, method=4)
                return out.getvalue()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError("pixel_limit_exceeded") from exc
    except ValueError:
        raise
    except (UnidentifiedImageError, OSError, EOFError, SyntaxError) as exc:
        raise ValueError("corrupted_image") from exc
