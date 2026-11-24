"""Double JPEG compression / re-quantization artifact detection via 8x8 DCT histograms."""

import numpy as np
from numpy.typing import NDArray
from scipy.fft import dctn

from app.forensics.base import (
    ForensicsThresholds,
    ImageForensicsContext,
    SignalAxis,
    SignalOutcome,
    SignalResult,
)

_AC_POSITIONS: tuple[tuple[int, int], ...] = ((0, 1), (1, 0), (1, 1), (2, 0), (0, 2))


def _compute_dct_comb_score(rgb: NDArray[np.uint8]) -> tuple[float, float]:
    """Compute periodicity (comb) score & zero-gap ratio across low-frequency 8x8 DCT AC bins."""
    y_chan = (
        0.299 * rgb[:, :, 0].astype(np.float32)
        + 0.587 * rgb[:, :, 1].astype(np.float32)
        + 0.114 * rgb[:, :, 2].astype(np.float32)
        - 128.0
    )
    h, w = y_chan.shape
    bh = min(h // 8, 128)
    bw = min(w // 8, 128)
    if bh < 4 or bw < 4:
        return 0.0, 0.0

    cropped = y_chan[: bh * 8, : bw * 8]
    blocks = cropped.reshape(bh, 8, bw, 8).transpose(0, 2, 1, 3)
    dct_blocks = dctn(blocks, axes=(2, 3), norm="ortho")

    comb_scores: list[float] = []
    gap_ratios: list[float] = []
    for r_pos, c_pos in _AC_POSITIONS:
        coeffs = np.rint(dct_blocks[:, :, r_pos, c_pos].ravel()).astype(np.int32)
        coeffs = coeffs[(coeffs >= -40) & (coeffs <= 40) & (coeffs != 0)]
        if coeffs.size < 120:
            continue
        hist, _ = np.histogram(coeffs, bins=81, range=(-40.5, 40.5))
        pos_hist = hist[42:75].astype(np.float64)
        total = float(np.sum(pos_hist))
        if total < 40.0:
            continue

        # Zero-gaps inside active histogram support indicate re-quantization mismatch
        nz_idx = np.flatnonzero(pos_hist > 0)
        if nz_idx.size >= 4:
            span = pos_hist[: int(nz_idx[-1]) + 1]
            gap_ratios.append(float(np.mean(span == 0)))

        # Normalized FFT peak on positive AC histogram detects periodic comb peaks
        centered = pos_hist - float(np.mean(pos_hist))
        spec = np.abs(np.fft.rfft(centered))
        if spec.size > 4 and float(np.sum(spec[1:])) > 0:
            high_spec = spec[3:]
            peak_ratio = float(np.max(high_spec) / (np.mean(high_spec) + 1e-6))
            comb_scores.append(peak_ratio)

    mean_comb = float(np.mean(comb_scores)) if comb_scores else 0.0
    mean_gap = float(np.mean(gap_ratios)) if gap_ratios else 0.0
    return mean_comb, mean_gap


def _estimate_jpeg_q_mean(qtables: dict[int, list[int]] | None) -> float | None:
    if not qtables or 0 not in qtables or not qtables[0]:
        return None
    luma_q = qtables[0]
    return float(sum(luma_q) / len(luma_q))


class DoubleJpegSignal:
    """Detect double JPEG quantization artifacts on JPEG images (status='n/a' for PNG/WebP)."""

    signal_name = "img_double_jpeg"
    display_name = "Dấu vết nén JPEG nhiều lần"
    target_axis: SignalAxis = "manipulation"
    default_weight = 0.12

    def analyze(self, ctx: ImageForensicsContext, thresholds: ForensicsThresholds) -> SignalOutcome:
        if ctx.format_name != "JPEG":
            return SignalOutcome(
                signal=SignalResult(
                    signal_name=self.signal_name,
                    display_name=self.display_name,
                    target_axis=self.target_axis,
                    value=None,
                    weight=self.default_weight,
                    status="n/a",
                    evidence="Tín hiệu kiểm tra nén JPEG lặp chỉ áp dụng cho tệp định dạng JPEG.",
                    details={"format": ctx.format_name},
                )
            )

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
                    evidence="Ảnh JPEG quá nhỏ để thống kê phân bố khối nén 8x8.",
                    details={"width": w, "height": h},
                )
            )

        comb_peak, gap_ratio = _compute_dct_comb_score(ctx.rgb_array)
        mean_q = _estimate_jpeg_q_mean(ctx.jpeg_quantization)

        # Normalize comb peak (natural single JPEG ~1.4-2.1; re-quantized often >2.6 + zero-gaps)
        comb_part = float(np.clip((comb_peak - 2.0) / 2.2, 0.0, 1.0))
        gap_part = float(np.clip((gap_ratio - 0.12) / 0.45, 0.0, 1.0))
        low_q_bonus = 0.15 if (mean_q is not None and mean_q >= 28.0) else 0.0
        score = float(np.clip(0.55 * comb_part + 0.45 * gap_part + low_q_bonus, 0.0, 1.0))

        limitations = [
            "Ảnh lưu lại hoặc gửi qua mạng xã hội cũng thường có dấu vết nén JPEG "
            "nhiều lần dù nội dung không bị cắt ghép."
        ]
        if score >= thresholds.double_jpeg_comb_trigger:
            evidence = (
                "Phát hiện dấu vết ảnh JPEG đã được lưu nén lại qua nhiều lần với mức chất lượng "
                "khác nhau (có thể do chỉnh sửa rồi xuất lại hoặc do gửi qua ứng dụng nén ảnh)."
            )
        else:
            evidence = "Chưa thấy dấu hiệu rõ rệt của việc nén lại JPEG nhiều lần bất thường."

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
                    "dct_comb_peak": round(comb_peak, 4),
                    "dct_zero_gap_ratio": round(gap_ratio, 4),
                    "luma_qtable_mean": round(mean_q, 2) if mean_q is not None else None,
                },
                limitations=limitations,
            )
        )
