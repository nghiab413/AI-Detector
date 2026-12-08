"""Perceptual image hashing (64-bit pHash/dHash), embedded image extraction & Hamming matcher."""

import hashlib
import io
import logging
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np
import pymupdf
from PIL import Image
from scipy.fft import dct

_MIN_EMBEDDED_IMAGE_DIM = 128
_MAX_EMBEDDED_IMAGES = 20
_MAX_HAMMING_DISTANCE = 10
logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ImageHashPair:
    """Cryptographic SHA-256 and perceptual 64-bit hashes for image comparison."""

    sha256: str
    phash: str | None = None
    dhash: str | None = None


def _bits_to_hex(bits: np.ndarray) -> str:
    val = 0
    for bit in bits.flat:
        val = (val << 1) | int(bool(bit))
    return f"{val:016x}"


def compute_perceptual_hashes_from_pil(img: Image.Image) -> tuple[str | None, str | None]:
    """Compute 64-bit `(pHash, dHash)` hex strings from an opened PIL image."""
    try:
        gray = img.convert("L")
        dhash_img = gray.resize((9, 8), Image.Resampling.LANCZOS)
        dhash_arr = np.asarray(dhash_img, dtype=np.int16)
        dhash_bits = dhash_arr[:, 1:] > dhash_arr[:, :-1]
        dhash_hex = _bits_to_hex(dhash_bits)

        phash_img = gray.resize((32, 32), Image.Resampling.LANCZOS)
        phash_arr = np.asarray(phash_img, dtype=np.float64)
        dct_rows = dct(phash_arr, type=2, axis=0, norm="ortho")
        dct_2d = dct(dct_rows, type=2, axis=1, norm="ortho")
        low_freq = dct_2d[:8, :8]
        ac_coeffs = low_freq.flatten()[1:]
        median_val = float(np.median(ac_coeffs))
        phash_bits = low_freq > median_val
        phash_hex = _bits_to_hex(phash_bits)
        return phash_hex, dhash_hex
    except Exception:
        return None, None


def compute_image_perceptual_hashes(image_path: Path) -> tuple[str | None, str | None]:
    """Compute 64-bit `(pHash, dHash)` hex strings cleanly from a disk image path."""
    try:
        with Image.open(image_path) as img:
            return compute_perceptual_hashes_from_pil(img)
    except Exception:
        return None, None


def _hash_image_bytes(raw_bytes: bytes, *, min_dim: int) -> ImageHashPair | None:
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            width, height = img.size
            if width < min_dim or height < min_dim:
                return None
            phash, dhash = compute_perceptual_hashes_from_pil(img)
        digest = hashlib.sha256(raw_bytes).hexdigest()
        return ImageHashPair(sha256=digest, phash=phash, dhash=dhash)
    except Exception:
        return None


def extract_embedded_image_hashes_pdf(
    raw_bytes: bytes,
    *,
    max_images: int = _MAX_EMBEDDED_IMAGES,
    min_dim: int = _MIN_EMBEDDED_IMAGE_DIM,
) -> list[dict[str, object]]:
    """Extract up to `max_images` distinct embedded image hashes from PDF."""
    seen_xrefs: set[int] = set()
    results: list[dict[str, object]] = []
    with pymupdf.open(stream=raw_bytes, filetype="pdf") as doc:  # type: ignore[no-untyped-call]
        for page in doc:
            for img_info in page.get_images(full=False):
                xref = int(img_info[0])
                if xref in seen_xrefs:
                    continue
                seen_xrefs.add(xref)
                try:
                    extracted = doc.extract_image(xref)
                except Exception as exc:
                    logger.debug(
                        "skip_unextractable_pdf_image",
                        extra={"xref": xref, "err": str(exc)},
                    )
                    continue
                img_bytes = extracted.get("image") if isinstance(extracted, dict) else None
                if not isinstance(img_bytes, bytes):
                    continue
                pair = _hash_image_bytes(img_bytes, min_dim=min_dim)
                if pair is not None:
                    results.append(
                        {
                            "index": len(results),
                            "sha256": pair.sha256,
                            "phash": pair.phash,
                            "dhash": pair.dhash,
                        }
                    )
                if len(results) >= max_images:
                    return results
    return results


def extract_embedded_image_hashes_docx(
    raw_bytes: bytes,
    *,
    max_images: int = _MAX_EMBEDDED_IMAGES,
    min_dim: int = _MIN_EMBEDDED_IMAGE_DIM,
) -> list[dict[str, object]]:
    """Extract up to `max_images` embedded `word/media/*` image hashes from DOCX."""
    results: list[dict[str, object]] = []
    with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
        for name in sorted(zf.namelist()):
            if not name.lower().startswith("word/media/"):
                continue
            try:
                img_bytes = zf.read(name)
            except Exception as exc:
                logger.debug("skip_unreadable_docx_media", extra={"member": name, "err": str(exc)})
                continue
            pair = _hash_image_bytes(img_bytes, min_dim=min_dim)
            if pair is not None:
                results.append(
                    {
                        "index": len(results),
                        "sha256": pair.sha256,
                        "phash": pair.phash,
                        "dhash": pair.dhash,
                    }
                )
            if len(results) >= max_images:
                return results
    return results


def hamming_distance_hex(hex_a: str | None, hex_b: str | None) -> int | None:
    """Compute bitwise Hamming distance between two 16-char hex perceptual hashes."""
    if not hex_a or not hex_b or len(hex_a) != len(hex_b):
        return None
    try:
        return (int(hex_a, 16) ^ int(hex_b, 16)).bit_count()
    except ValueError:
        return None


def compare_image_hash_pairs(
    source: ImageHashPair,
    target: ImageHashPair,
    *,
    max_hamming: int = _MAX_HAMMING_DISTANCE,
) -> tuple[Literal["image_sha256", "image_perceptual"], float, int] | None:
    """Compare SHA-256 and perceptual hashes according to docs/specs/13-similarity-spec.md."""
    if source.sha256 and target.sha256 and source.sha256.lower() == target.sha256.lower():
        return "image_sha256", 100.0, 0

    distances: list[int] = []
    d_phash = hamming_distance_hex(source.phash, target.phash)
    if d_phash is not None:
        distances.append(d_phash)
    d_dhash = hamming_distance_hex(source.dhash, target.dhash)
    if d_dhash is not None:
        distances.append(d_dhash)
    if not distances:
        return None

    d_min = min(distances)
    if d_min > max_hamming:
        return None
    if d_min <= 5:
        pct = round(99.0 - d_min * 1.8, 2)
    else:
        pct = round(89.0 - (d_min - 6) * 4.75, 2)
    return "image_perceptual", max(0.0, min(100.0, pct)), d_min
