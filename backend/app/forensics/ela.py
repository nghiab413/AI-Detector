"""Error Level Analysis (ELA) signal and visual heatmap overlay generator."""

import io

import cv2
import numpy as np
from numpy.typing import NDArray
from PIL import Image

from app.forensics.base import (
    DerivedOverlay,
    ForensicsThresholds,
    ImageForensicsContext,
    SignalAxis,
    SignalOutcome,
    SignalResult,
)

_MAX_OVERLAY_DIM = 1024


def _compute_ela_map(rgb: NDArray[np.uint8], quality: int) -> NDArray[np.float32]:
    """Re-save RGB image as JPEG at reference quality and return per-pixel mean absolute error."""
    buf = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(buf, format="JPEG", quality=quality)
    buf.seek(0)
    with Image.open(buf) as resaved:
        resaved_arr = np.asarray(resaved.convert("RGB"), dtype=np.float32)
    diff = np.abs(rgb.astype(np.float32) - resaved_arr)
    return np.mean(diff, axis=2, dtype=np.float32)


def _build_ela_overlay(rgb: NDArray[np.uint8], ela_map: NDArray[np.float32]) -> DerivedOverlay:
    """Blend original image with colorized ELA heatmap and encode as PNG bytes."""
    p99 = float(np.percentile(ela_map, 99.5))
    scale = max(p99, 1.0)
    norm_u8 = np.clip((ela_map / scale) * 255.0, 0, 255).astype(np.uint8)
    heat_bgr = cv2.applyColorMap(norm_u8, cv2.COLORMAP_INFERNO)
    heat_rgb = cv2.cvtColor(heat_bgr, cv2.COLOR_BGR2RGB)
    blended = np.clip(0.55 * rgb.astype(np.float32) + 0.45 * heat_rgb.astype(np.float32), 0, 255)
    out_img = Image.fromarray(blended.astype(np.uint8), mode="RGB")
    if max(out_img.size) > _MAX_OVERLAY_DIM:
        out_img.thumbnail((_MAX_OVERLAY_DIM, _MAX_OVERLAY_DIM), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out_img.save(buf, format="PNG", optimize=True)
    return DerivedOverlay(
        kind="ela_heatmap",
        label="Bản đồ nhiệt vùng nghi chỉnh sửa (ELA)",
        filename="ela_heatmap.png",
        png_bytes=buf.getvalue(),
        width=out_img.width,
        height=out_img.height,
    )


def _block_statistics(
    ela_map: NDArray[np.float32], block_size: int
) -> tuple[float, float, float, float]:
    """Compute robust block-level ELA Z-score, peak ratio, and high-anomaly cluster share."""
    h, w = ela_map.shape
    bh = max(1, h // block_size)
    bw = max(1, w // block_size)
    trimmed = ela_map[: bh * block_size, : bw * block_size]
    blocks = trimmed.reshape(bh, block_size, bw, block_size).mean(axis=(1, 3))

    median_val = float(np.median(blocks))
    mad = float(np.median(np.abs(blocks - median_val)))
    robust_sigma = max(1.4826 * mad, 0.35)
    z_grid = (blocks - median_val) / robust_sigma

    p98_z = float(np.percentile(z_grid, 98))
    peak_ratio = float(np.percentile(blocks, 98) / max(median_val, 0.5))
    hotspot_fraction = float(np.mean(z_grid > 3.5))
    return median_val, p98_z, peak_ratio, hotspot_fraction


class ElaSignal:
    """Error Level Analysis detecting localized recompression anomalies + heatmap overlay."""

    signal_name = "img_ela"
    display_name = "Phân tích mức sai lệch nén ảnh (ELA)"
    target_axis: SignalAxis = "manipulation"
    default_weight = 0.28

    def analyze(self, ctx: ImageForensicsContext, thresholds: ForensicsThresholds) -> SignalOutcome:
        h, w = ctx.rgb_array.shape[:2]
        if min(h, w) < thresholds.min_signal_dim:
            return SignalOutcome(
                signal=SignalResult(
                    signal_name=self.signal_name,
                    display_name=self.display_name,
                    target_axis=self.target_axis,
                    value=None,
                    weight=self.default_weight,
                    status="n/a",
                    evidence="Ảnh có kích thước quá nhỏ để phân tích sai lệch nén theo từng vùng.",
                    details={"width": w, "height": h},
                )
            )

        if ctx.format_name == "PNG":
            return SignalOutcome(
                signal=SignalResult(
                    signal_name=self.signal_name,
                    display_name=self.display_name,
                    target_axis=self.target_axis,
                    value=None,
                    weight=self.default_weight,
                    status="n/a",
                    evidence=(
                        "Ảnh định dạng PNG không nén mất dữ liệu nên kỹ thuật so sánh mức nén "
                        "(ELA) không áp dụng đáng tin cậy."
                    ),
                    details={"format": ctx.format_name},
                    limitations=[
                        "Ảnh PNG không mất dữ liệu không phù hợp cho phân tích sai lệch nén (ELA)."
                    ],
                )
            )

        ela_map = _compute_ela_map(ctx.rgb_array, quality=thresholds.ela_quality)
        block_size = min(thresholds.ela_block_size, max(8, min(h, w) // 4))
        median_val, p98_z, peak_ratio, hotspot_fraction = _block_statistics(ela_map, block_size)
        overlay = _build_ela_overlay(ctx.rgb_array, ela_map)

        limitations: list[str] = []
        if median_val < 1.2:
            limitations.append(
                "Mức sai lệch nén toàn ảnh rất phẳng (thường do ảnh bị nén lại nhiều lần "
                "hoặc nén chất lượng thấp), làm giảm độ tin cậy của ELA."
            )

        z_component = float(
            np.clip((p98_z - 1.8) / max(thresholds.ela_zscore_trigger * 2.2, 1.0), 0.0, 1.0)
        )
        ratio_component = float(np.clip((peak_ratio - 1.5) / 4.0, 0.0, 1.0))
        cluster_bonus = float(np.clip(hotspot_fraction * 3.0, 0.0, 0.25))
        score = float(
            np.clip(0.55 * z_component + 0.35 * ratio_component + cluster_bonus, 0.0, 1.0)
        )

        # Dampen score slightly on uniformly flat/recompressed low-energy ELA maps
        if median_val < 0.8 and p98_z < 4.5:
            score = min(score, 0.35)

        if score >= 0.60:
            evidence = (
                "Phát hiện một số vùng trên ảnh có mức sai lệch khi nén lại cao bất thường so với "
                "phần nền xung quanh — dấu hiệu thường gặp khi có vùng bị cắt ghép hoặc chèn thêm."
            )
        elif score >= 0.35:
            evidence = (
                "Có vài điểm chênh lệch mức nén nhẹ so với nền "
                "(có thể do vùng viền tương phản mạnh hoặc chỉnh sửa cục bộ nhẹ)."
            )
        else:
            evidence = (
                "Mức sai lệch khi nén lại phân bố khá đồng đều trên toàn ảnh, "
                "chưa thấy vùng vá ghép nổi bật."
            )

        return SignalOutcome(
            signal=SignalResult(
                signal_name=self.signal_name,
                display_name=self.display_name,
                target_axis=self.target_axis,
                value=round(score, 4),
                weight=self.default_weight,
                status="ok",
                evidence=evidence,
                details={
                    "median_block_error": round(median_val, 4),
                    "p98_zscore": round(p98_z, 4),
                    "peak_to_median_ratio": round(peak_ratio, 4),
                    "hotspot_fraction": round(hotspot_fraction, 4),
                    "has_heatmap": True,
                },
                limitations=limitations,
            ),
            overlay=overlay,
        )
