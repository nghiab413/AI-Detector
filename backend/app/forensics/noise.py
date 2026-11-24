"""Block-level high-frequency noise inconsistency forensics signal."""

import numpy as np
from numpy.typing import NDArray

from app.forensics.base import (
    ForensicsThresholds,
    ImageForensicsContext,
    SignalAxis,
    SignalOutcome,
    SignalResult,
)


def _extract_hh_noise_residual(rgb: NDArray[np.uint8]) -> NDArray[np.float32]:
    """Extract 2D diagonal high-pass (HH) residual insensitive to smooth gradients and edges."""
    gray = (
        0.299 * rgb[:, :, 0].astype(np.float32)
        + 0.587 * rgb[:, :, 1].astype(np.float32)
        + 0.114 * rgb[:, :, 2].astype(np.float32)
    )
    residual = 0.25 * (gray[:-1, :-1] - gray[:-1, 1:] - gray[1:, :-1] + gray[1:, 1:])
    return np.asarray(residual, dtype=np.float32)


def _block_noise_sigmas(rgb: NDArray[np.uint8], block_size: int) -> tuple[NDArray[np.float32], int]:
    """Estimate per-block noise sigma via MAD on non-saturated image blocks."""
    residual = _extract_hh_noise_residual(rgb)
    gray = np.mean(rgb[:-1, :-1].astype(np.float32), axis=2)
    h, w = residual.shape
    bh = h // block_size
    bw = w // block_size
    if bh < 2 or bw < 2:
        return np.array([], dtype=np.float32), 0

    sigmas: list[float] = []
    for r in range(bh):
        for c in range(bw):
            r0, r1 = r * block_size, (r + 1) * block_size
            c0, c1 = c * block_size, (c + 1) * block_size
            patch_luma = gray[r0:r1, c0:c1]
            mean_luma = float(np.mean(patch_luma))
            if mean_luma < 8.0 or mean_luma > 247.0:
                continue
            patch_res = residual[r0:r1, c0:c1]
            sigma = float(np.median(np.abs(patch_res)) / 0.6745)
            sigmas.append(sigma)
    return np.asarray(sigmas, dtype=np.float32), bh * bw


class NoiseInconsistencySignal:
    """Detect localized noise-floor divergence indicative of spliced or heavily retouched areas."""

    signal_name = "img_noise_inconsistency"
    display_name = "Độ đồng nhất nhiễu cảm biến theo vùng"
    target_axis: SignalAxis = "manipulation"
    default_weight = 0.22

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
                    evidence="Ảnh quá nhỏ để chia ô so sánh độ đồng nhất nhiễu giữa các vùng.",
                    details={"width": w, "height": h},
                )
            )

        block_size = min(thresholds.noise_block_size, max(8, min(h, w) // 4))
        sigmas, total_blocks = _block_noise_sigmas(ctx.rgb_array, block_size)
        if sigmas.size < 6:
            return SignalOutcome(
                signal=SignalResult(
                    signal_name=self.signal_name,
                    display_name=self.display_name,
                    target_axis=self.target_axis,
                    value=None,
                    weight=self.default_weight,
                    status="n/a",
                    evidence=(
                        "Ảnh có quá nhiều vùng quá sáng hoặc quá tối nên không đủ vùng chuẩn để "
                        "so sánh độ nhiễu."
                    ),
                    details={"valid_blocks": int(sigmas.size), "total_blocks": total_blocks},
                )
            )

        median_sigma = float(np.median(sigmas))
        mad = float(np.median(np.abs(sigmas - median_sigma)))
        robust_scale = max(1.4826 * mad, 0.15)
        z_abs = np.abs(sigmas - median_sigma) / robust_scale
        p95_z = float(np.percentile(z_abs, 95))
        p95_sigma = float(np.percentile(sigmas, 95))
        p05_sigma = float(np.percentile(sigmas, 5))
        spread_ratio = max(
            p95_sigma / max(median_sigma, 0.2),
            median_sigma / max(p05_sigma, 0.2),
        )

        limitations: list[str] = []
        if median_sigma < 0.25:
            limitations.append(
                "Ảnh có bề mặt rất mịn hoặc đã qua bộ lọc làm mịn/nén mạnh "
                "nên tín hiệu nhiễu cảm biến kém rõ nét."
            )

        z_part = float(
            np.clip((p95_z - 1.6) / max(thresholds.noise_zscore_trigger * 2.0, 1.0), 0.0, 1.0)
        )
        ratio_part = float(np.clip((spread_ratio - 1.45) / 2.2, 0.0, 1.0))
        score = float(np.clip(0.55 * z_part + 0.45 * ratio_part, 0.0, 1.0))

        if score >= 0.60:
            evidence = (
                "Mức nhiễu hạt giữa một số vùng trên ảnh chênh lệch đáng kể so với phần còn lại — "
                "thường xảy ra khi ghép thêm chi tiết từ nguồn ảnh khác hoặc làm mịn cục bộ."
            )
        elif score >= 0.35:
            evidence = (
                "Độ nhiễu giữa các vùng có khác biệt nhẹ (có thể do vùng ánh sáng khác nhau hoặc "
                "bề mặt trơn xen lẫn chi tiết phức tạp)."
            )
        else:
            evidence = "Nhiễu cảm biến phân bố tương đối đồng nhất giữa các vùng trên toàn ảnh."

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
                    "valid_blocks": int(sigmas.size),
                    "median_sigma": round(median_sigma, 4),
                    "p95_zscore": round(p95_z, 4),
                    "spread_ratio": round(spread_ratio, 4),
                },
                limitations=limitations,
            )
        )
