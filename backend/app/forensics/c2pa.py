"""C2PA / Content Credentials forensics signal with graceful fallback when absent."""

import importlib
import json
import re

from app.forensics.base import (
    ForensicsThresholds,
    ImageForensicsContext,
    SignalAxis,
    SignalOutcome,
    SignalResult,
    sanitize_text,
)

_C2PA_AI_RE = re.compile(
    r"(?i)(trainedalgorithmicmedia|compositewithtrainedalgorithmicmedia|"
    r"algorithmicmedia|firefly|dall[\s\-]?e|midjourney|stable\s*diffusion)"
)
_C2PA_EDIT_RE = re.compile(r"(?i)(c2pa\.edited|c2pa\.drawing|c2pa\.placed|photoshop|lightroom)")
_C2PA_CAPTURE_RE = re.compile(r"(?i)(digitalcapture|c2pa\.created)")
_MAX_JUMBF_SCAN = 1_048_576


def _try_c2pa_library(image_bytes: bytes, format_name: str) -> tuple[bool, bool, str] | None:
    """Use optional `c2pa` library if installed; return (found, verified, manifest_text)."""
    try:
        c2pa_mod = importlib.import_module("c2pa")
    except ImportError:
        return None

    mime = {
        "JPEG": "image/jpeg",
        "PNG": "image/png",
        "WEBP": "image/webp",
    }.get(format_name, "application/octet-stream")
    try:
        reader_cls = getattr(c2pa_mod, "Reader", None)
        if reader_cls is None:
            return None
        with reader_cls.from_stream(mime, image_bytes) as reader:
            raw_json = str(reader.json())
            parsed = json.loads(raw_json)
            validation_status = parsed.get("validation_status", [])
            verified = isinstance(validation_status, list) and len(validation_status) == 0
            return True, verified, sanitize_text(raw_json, max_len=4096)
    except Exception:
        return None


def _scan_jumbf_c2pa(image_bytes: bytes) -> str | None:
    """Detect raw JUMBF/C2PA boxes purely in Python (always treated as unverified)."""
    window = image_bytes[:_MAX_JUMBF_SCAN]
    idx = window.find(b"jumb")
    if idx == -1:
        idx = window.find(b"c2pa")
    if idx == -1:
        return None
    # Require explicit C2PA label near JUMBF box to prevent false positives on random binary
    snippet = window[max(0, idx - 16) : min(len(window), idx + 65536)]
    if b"c2pa" not in snippet.lower():
        return None
    printable = re.findall(rb"[ -~]{4,}", snippet)
    joined = " ".join(chunk.decode("ascii", errors="ignore") for chunk in printable[:256])
    return sanitize_text(joined, max_len=4096)


class C2paSignal:
    """Read C2PA Content Credentials when present; return status='n/a' otherwise."""

    signal_name = "img_c2pa"
    display_name = "Chứng thực nguồn gốc Content Credentials (C2PA)"
    target_axis: SignalAxis = "both"
    default_weight = 0.20

    def analyze(self, ctx: ImageForensicsContext, thresholds: ForensicsThresholds) -> SignalOutcome:
        del thresholds
        lib_res = _try_c2pa_library(ctx.image_bytes, ctx.format_name)
        verified = False
        manifest_text: str | None = None
        source = "none"

        if lib_res is not None:
            found, verified, manifest_text = lib_res
            if found:
                source = "c2pa_library"
        if manifest_text is None:
            manifest_text = _scan_jumbf_c2pa(ctx.image_bytes)
            if manifest_text is not None:
                source = "jumbf_unverified"
                verified = False

        if not manifest_text:
            return SignalOutcome(
                signal=SignalResult(
                    signal_name=self.signal_name,
                    display_name=self.display_name,
                    target_axis=self.target_axis,
                    value=None,
                    weight=self.default_weight,
                    status="n/a",
                    evidence=(
                        "Ảnh không gắn chứng thực nguồn gốc Content Credentials (C2PA); "
                        "đa số ảnh thông thường hiện nay chưa có thông tin này."
                    ),
                    details={"present": False, "verified": False, "source": "none"},
                )
            )

        limitations: list[str] = []
        if not verified:
            limitations.append(
                "Chữ ký Content Credentials (C2PA) trong ảnh chưa được "
                "xác minh chuỗi chứng chỉ tin cậy."
            )

        if _C2PA_AI_RE.search(manifest_text):
            val = 0.92 if verified else 0.85
            evidence = (
                "Ảnh chứa khai báo Content Credentials (C2PA) cho biết nội dung tạo bằng công cụ AI"
                + (
                    " (chữ ký hợp lệ)."
                    if verified
                    else " (lưu ý: chữ ký chưa xác minh chuỗi tin cậy)."
                )
            )
            claim = "ai_generated"
        elif _C2PA_EDIT_RE.search(manifest_text):
            val = 0.78 if verified else 0.68
            evidence = "Ảnh chứa lịch sử Content Credentials (C2PA) ghi nhận đã qua chỉnh sửa" + (
                "." if verified else " (chữ ký chưa xác minh chuỗi tin cậy)."
            )
            claim = "edited"
        elif _C2PA_CAPTURE_RE.search(manifest_text):
            val = 0.05 if verified else 0.18
            evidence = (
                "Ảnh có chứng thực Content Credentials (C2PA) ghi nhận chụp từ thiết bị gốc"
                + (
                    " với chữ ký hợp lệ."
                    if verified
                    else " nhưng chữ ký chưa được xác minh chuỗi tin cậy."
                )
            )
            claim = "camera_capture"
        else:
            val = 0.25
            evidence = (
                "Ảnh có chứa dữ liệu Content Credentials (C2PA) nhưng "
                "không nêu rõ công cụ tạo hay chỉnh sửa."
            )
            claim = "unknown"

        return SignalOutcome(
            signal=SignalResult(
                signal_name=self.signal_name,
                display_name=self.display_name,
                target_axis=self.target_axis,
                value=val,
                weight=self.default_weight,
                status="ok",
                evidence=evidence,
                details={"present": True, "verified": verified, "claim": claim, "source": source},
                limitations=limitations,
            )
        )
