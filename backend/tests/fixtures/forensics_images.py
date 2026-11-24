"""Programmatic synthetic image fixtures for Phase 6 forensics unit, edge & calibration tests."""

import io
import struct

import numpy as np
import piexif
from numpy.typing import NDArray
from PIL import Image, ImageDraw, PngImagePlugin


def _build_natural_scene(width: int = 512, height: int = 512, seed: int = 42) -> NDArray[np.uint8]:
    """Create a deterministic, natural-like multi-frequency image with uniform sensor noise."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    r_ch = 95.0 + 45.0 * np.sin(xx / 48.0) * np.cos(yy / 60.0) + 35.0 * (yy / max(height, 1))
    g_ch = 110.0 + 40.0 * np.cos((xx + yy) / 72.0) + 25.0 * (xx / max(width, 1))
    b_ch = 125.0 + 35.0 * np.sin((xx - yy) / 55.0) + 20.0 * np.cos(yy / 42.0)

    # Add multi-scale organic blobs
    for _ in range(18):
        cx = float(rng.uniform(0.1 * width, 0.9 * width))
        cy = float(rng.uniform(0.1 * height, 0.9 * height))
        rad = float(rng.uniform(0.04 * min(width, height), 0.14 * min(width, height)))
        amp = float(rng.uniform(-28.0, 28.0))
        blob = amp * np.exp(-(((xx - cx) ** 2 + (yy - cy) ** 2) / (2.0 * rad * rad)))
        r_ch += blob
        g_ch += blob * 0.85
        b_ch += blob * 0.7

    # Uniform sensor noise across the whole frame
    noise = rng.normal(0.0, 4.5, size=(height, width, 3)).astype(np.float32)
    rgb = np.stack([r_ch, g_ch, b_ch], axis=2) + noise
    return np.clip(rgb, 12, 242).astype(np.uint8)


def _encode_jpeg_with_exif(
    img: Image.Image,
    *,
    quality: int = 92,
    make: str = "Nikon",
    model: str = "NIKON Z6",
    software: str | None = None,
    dt_orig: str = "2026:05:10 14:20:00",
    dt_mod: str = "2026:05:10 14:20:00",
    thumb_img: Image.Image | None = None,
) -> bytes:
    zeroth: dict[int, object] = {
        piexif.ImageIFD.Make: make.encode("utf-8"),
        piexif.ImageIFD.Model: model.encode("utf-8"),
        piexif.ImageIFD.DateTime: dt_mod.encode("utf-8"),
    }
    if software is not None:
        zeroth[piexif.ImageIFD.Software] = software.encode("utf-8")
    exif_ifd: dict[int, object] = {
        piexif.ExifIFD.DateTimeOriginal: dt_orig.encode("utf-8"),
        piexif.ExifIFD.DateTimeDigitized: dt_orig.encode("utf-8"),
    }
    exif_dict: dict[str, object] = {"0th": zeroth, "Exif": exif_ifd, "1st": {}, "GPS": {}}
    if thumb_img is not None:
        tbuf = io.BytesIO()
        thumb_img.resize((64, 64)).save(tbuf, format="JPEG", quality=80)
        exif_dict["thumbnail"] = tbuf.getvalue()
    exif_bytes = piexif.dump(exif_dict)
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=quality, exif=exif_bytes)
    return out.getvalue()


def make_clean_camera_jpeg(width: int = 512, height: int = 512, seed: int = 42) -> bytes:
    """Clean single-saved camera JPEG with consistent Nikon EXIF and matching thumbnail."""
    arr = _build_natural_scene(width, height, seed=seed)
    img = Image.fromarray(arr, mode="RGB")
    return _encode_jpeg_with_exif(img, quality=92, thumb_img=img)


def make_no_exif_jpeg(width: int = 512, height: int = 512, seed: int = 43) -> bytes:
    """Clean photo saved without EXIF (simulating messaging app / screenshot strip)."""
    arr = _build_natural_scene(width, height, seed=seed)
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGB").save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def make_spliced_jpeg(width: int = 512, height: int = 512, seed: int = 101) -> bytes:
    """JPEG saved at low quality, then spliced with a high-noise/sharp patch and resaved."""
    base_arr = _build_natural_scene(width, height, seed=seed)
    step1 = io.BytesIO()
    Image.fromarray(base_arr, mode="RGB").save(step1, format="JPEG", quality=62)
    step1.seek(0)
    with Image.open(step1) as reopened:
        canvas = np.asarray(reopened.convert("RGB"), dtype=np.uint8).copy()

    # Splice a fresh high-frequency + strong-noise textured rectangle into the center
    rng = np.random.default_rng(seed + 7)
    y0, y1 = height // 3, (2 * height) // 3
    x0, x1 = width // 3, (2 * width) // 3
    ph, pw = y1 - y0, x1 - x0
    patch = rng.normal(135.0, 26.0, size=(ph, pw, 3))
    patch[::4, :, 0] += 35.0
    patch[:, ::4, 2] -= 30.0
    canvas[y0:y1, x0:x1] = np.clip(patch, 10, 245).astype(np.uint8)

    out = io.BytesIO()
    Image.fromarray(canvas, mode="RGB").save(out, format="JPEG", quality=96)
    return out.getvalue()


def make_copy_move_jpeg(width: int = 512, height: int = 512, seed: int = 202) -> bytes:
    """Textured image with a rich 128x128 region cloned verbatim to a distant location."""
    arr = _build_natural_scene(width, height, seed=seed)
    img = Image.fromarray(arr, mode="RGB")
    draw = ImageDraw.Draw(img)
    rng = np.random.default_rng(seed)

    # Draw distinctive non-repeating geometric landmarks across the image
    for idx in range(70):
        x = int(rng.integers(10, width - 30))
        y = int(rng.integers(10, height - 30))
        sz = int(rng.integers(6, 22))
        col = (
            int(rng.integers(25, 235)),
            int(rng.integers(25, 235)),
            int(rng.integers(25, 235)),
        )
        if idx % 2 == 0:
            draw.rectangle([x, y, x + sz, y + sz], fill=col, outline=(20, 20, 20))
        else:
            draw.polygon([(x, y), (x + sz, y + sz // 2), (x + sz // 3, y + sz)], fill=col)

    # Add extra dense detail inside source clone region scaled to image dimensions
    side = min(width, height)
    patch = max(64, side // 4)
    s0 = max(16, side // 14)
    s1 = s0 + patch
    d0 = side - patch - s0
    d1 = d0 + patch
    for _ in range(45):
        x = int(rng.integers(s0 + 4, s1 - 14))
        y = int(rng.integers(s0 + 4, s1 - 14))
        sz = int(rng.integers(4, 14))
        col = (
            int(rng.integers(30, 240)),
            int(rng.integers(30, 240)),
            int(rng.integers(30, 240)),
        )
        draw.ellipse([x, y, x + sz, y + sz], fill=col, outline=(250, 250, 250))

    cloned_arr = np.asarray(img, dtype=np.uint8).copy()
    cloned_arr[d0:d1, d0:d1] = cloned_arr[s0:s1, s0:s1]
    out = io.BytesIO()
    Image.fromarray(cloned_arr, mode="RGB").save(out, format="JPEG", quality=95)
    return out.getvalue()


def make_recompressed_jpeg(width: int = 512, height: int = 512, seed: int = 303) -> bytes:
    """JPEG compressed repeatedly at different qualities (Q=95 -> Q=70 -> Q=55)."""
    arr = _build_natural_scene(width, height, seed=seed)
    data = io.BytesIO()
    Image.fromarray(arr, mode="RGB").save(data, format="JPEG", quality=95)
    for q in (70, 55):
        data.seek(0)
        with Image.open(data) as tmp:
            nxt = io.BytesIO()
            tmp.convert("RGB").save(nxt, format="JPEG", quality=q)
            data = nxt
    return data.getvalue()


def make_photoshop_exif_jpeg(width: int = 512, height: int = 512, seed: int = 404) -> bytes:
    """JPEG with Photoshop EXIF, conflicting timestamps, and mismatched embedded thumbnail."""
    arr = _build_natural_scene(width, height, seed=seed)
    img = Image.fromarray(arr, mode="RGB")
    wrong_thumb = Image.new("RGB", (64, 64), color=(230, 30, 30))
    return _encode_jpeg_with_exif(
        img,
        quality=90,
        software="Adobe Photoshop 2025 (Windows)",
        dt_orig="2026:05:10 14:20:00",
        dt_mod="2026:05:12 09:45:12",
        thumb_img=wrong_thumb,
    )


def make_sd_png(width: int = 512, height: int = 512, seed: int = 505) -> bytes:
    """PNG carrying a Stable Diffusion `parameters` text chunk."""
    arr = _build_natural_scene(width, height, seed=seed)
    info = PngImagePlugin.PngInfo()
    info.add_text(
        "parameters",
        "ultra detailed landscape, golden hour\n"
        "Steps: 30, Sampler: DPM++ 2M Karras, CFG scale: 7.5, Seed: 987654321, Model: sd_xl_base",
    )
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGB").save(buf, format="PNG", pnginfo=info)
    return buf.getvalue()


def make_periodic_ai_spectrum_jpeg(width: int = 512, height: int = 512, seed: int = 606) -> bytes:
    """Synthetic image exhibiting strong periodic upsampling checkerboard spectrum peaks."""
    arr = _build_natural_scene(width, height, seed=seed).astype(np.float32)
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    # Periodic upsampling grid artifact (transposed convolution signature)
    grid = 18.0 * np.cos(2.0 * np.pi * xx / 4.0) * np.cos(2.0 * np.pi * yy / 4.0)
    arr += grid[:, :, None]
    out = io.BytesIO()
    Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGB").save(
        out, format="JPEG", quality=94
    )
    return out.getvalue()


def _inject_jpeg_app11(jpeg_bytes: bytes, payload: bytes) -> bytes:
    """Inject a valid JPEG APP11 (0xFFEB) segment immediately after SOI (0xFFD8)."""
    seg_len = len(payload) + 2
    header = b"\xff\xeb" + struct.pack(">H", seg_len)
    return jpeg_bytes[:2] + header + payload + jpeg_bytes[2:]


def make_c2pa_ai_jpeg() -> bytes:
    """Valid JPEG carrying a synthetic JUMBF C2PA manifest declaring AI generation."""
    base = make_clean_camera_jpeg(256, 256, seed=701)
    jumbf = b"jumbc2pa c2ma c2as c2pa.actions trainedAlgorithmicMedia generator=Adobe Firefly"
    return _inject_jpeg_app11(base, jumbf)


def make_c2pa_camera_jpeg() -> bytes:
    """Valid JPEG carrying a synthetic JUMBF C2PA manifest declaring digitalCapture."""
    base = make_clean_camera_jpeg(256, 256, seed=702)
    jumbf = b"jumbc2pa c2ma c2as c2pa.created digitalCapture camera=Leica M11-P"
    return _inject_jpeg_app11(base, jumbf)


def make_corrupt_exif_jpeg() -> bytes:
    """Valid JPEG whose APP1 EXIF segment contains intentionally malformed TIFF bytes."""
    base = make_no_exif_jpeg(128, 128, seed=801)
    bad_exif = b"Exif\x00\x00MM\x00*\xff\xff\xff\xff" + b"\xab" * 40
    seg = b"\xff\xe1" + struct.pack(">H", len(bad_exif) + 2) + bad_exif
    return base[:2] + seg + base[2:]


def make_malicious_metadata_jpeg() -> bytes:
    """Valid JPEG carrying oversized 12KB EXIF strings with RTLO, NUL, and control characters."""
    arr = _build_natural_scene(128, 128, seed=802)
    img = Image.fromarray(arr, mode="RGB")
    evil_str = "Photoshop \u202e\x07\x1b<script>alert(1)</script> " + ("A" * 12_000)
    return _encode_jpeg_with_exif(img, quality=88, software=evil_str)


def make_exotic_mode_images() -> dict[str, bytes]:
    """Return boundary and exotic color-mode images: 1x1, 32x32, L, RGBA, P, CMYK, animated WebP."""
    samples: dict[str, bytes] = {}

    for label, mode, fmt, size in (
        ("1x1_png", "RGB", "PNG", (1, 1)),
        ("32x32_jpeg", "RGB", "JPEG", (32, 32)),
        ("grayscale_L", "L", "PNG", (160, 160)),
        ("rgba_png", "RGBA", "PNG", (160, 160)),
        ("palette_P", "P", "PNG", (160, 160)),
        ("cmyk_jpeg", "CMYK", "JPEG", (160, 160)),
    ):
        base = Image.fromarray(_build_natural_scene(size[0], size[1], seed=900), mode="RGB")
        converted = base.convert(mode)
        buf = io.BytesIO()
        converted.save(buf, format=fmt)
        samples[label] = buf.getvalue()

    # Animated 2-frame WebP
    f1 = Image.fromarray(_build_natural_scene(160, 160, seed=901), mode="RGB")
    f2 = Image.fromarray(_build_natural_scene(160, 160, seed=902), mode="RGB")
    wbuf = io.BytesIO()
    f1.save(wbuf, format="WEBP", save_all=True, append_images=[f2], duration=100, loop=0)
    samples["animated_webp"] = wbuf.getvalue()
    return samples
