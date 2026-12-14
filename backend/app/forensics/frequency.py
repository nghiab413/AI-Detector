"""2D FFT frequency spectrum analysis for AI upsampling / GAN checkerboard artifacts."""

import numpy as np
from numpy.typing import NDArray
from PIL import Image

from app.forensics.base import (
    ForensicsThresholds,
    ImageForensicsContext,
    SignalAxis,
    SignalOutcome,
    SignalResult,
)

_MAX_FFT_SIDE = 512


def _analyze_2d_spectrum(rgb: NDArray[np.uint8]) -> tuple[float, float, float, int]:
    """Compute 2D FFT off-axis spike Z-score, radial peak Z-score, and high/mid ratio."""
    h, w = rgb.shape[:2]
    side = min(h, w, _MAX_FFT_SIDE)
    gray_img = Image.fromarray(rgb, mode="RGB").convert("L")
    if h != side or w != side:
        gray_img = gray_img.resize((side, side), Image.Resampling.LANCZOS)
    arr = np.asarray(gray_img, dtype=np.float64)
    arr -= float(np.mean(arr))

    win = np.outer(np.hanning(side), np.hanning(side))
    fft_shift = np.fft.fftshift(np.fft.fft2(arr * win))
    mag = np.log1p(np.abs(fft_shift))

    cy, cx = side // 2, side // 2
    yy, xx = np.indices((side, side))
    radii = np.sqrt((yy - cy) ** 2 + (xx - cx) ** 2).astype(np.int32)
    max_r = side // 2
    radial_sum = np.bincount(radii.ravel(), weights=mag.ravel(), minlength=max_r + 1)
    radial_cnt = np.bincount(radii.ravel(), minlength=max_r + 1)
    profile = (radial_sum[:max_r] / np.maximum(radial_cnt[:max_r], 1)).astype(np.float64)

    start_r = max(4, max_r // 10)
    end_r = max(start_r + 8, max_r - 2)
    band = profile[start_r:end_r]

    # 1. Off-axis 2D isolated spike detector (catches GAN/Diffusion upsampling grid peaks)
    annulus_mask = (
        (radii >= start_r) & (radii < end_r) & (np.abs(yy - cy) > 2) & (np.abs(xx - cx) > 2)
    )
    annulus_r = radii[annulus_mask]
    annulus_excess = mag[annulus_mask] - profile[annulus_r]
    if annulus_excess.size >= 32:
        med_ex = float(np.median(annulus_excess))
        mad_ex = float(np.median(np.abs(annulus_excess - med_ex)))
        scale_2d = max(1.4826 * mad_ex, 0.15)
        z_2d = (annulus_excess - med_ex) / scale_2d
        # Use 4th-largest spike to require conjugate-symmetric periodic grid peaks
        # rather than a single lucky random noise outlier in ~180k FFT bins.
        top4 = np.partition(z_2d, -4)[-4:]
        max_2d_z = float(np.min(top4))
    else:
        max_2d_z = 0.0

    # 2. Azimuthal radial profile peak detector
    baseline = np.empty_like(band)
    for idx in range(band.size):
        lo = max(0, idx - 4)
        hi = min(band.size, idx + 5)
        baseline[idx] = float(np.median(band[lo:hi]))
    residual = band - baseline
    mad_rad = float(np.median(np.abs(residual - float(np.median(residual)))))
    max_rad_z = float(np.max(residual / max(1.4826 * mad_rad, 0.15))) if band.size else 0.0

    # 3. High-to-mid frequency energy ratio
    mid_band = profile[max(2, max_r // 12) : max(6, max_r // 3)]
    high_band = profile[max(6, (max_r * 2) // 3) : end_r]
    hf_ratio = float(np.mean(high_band) / max(float(np.mean(mid_band)), 0.1))
    return max_2d_z, max_rad_z, hf_ratio, int(band.size)


class FrequencySpectrumSignal:
    """Analyze 2D FFT spectrum for periodic upsampling peaks & high-frequency anomalies."""

    signal_name = "img_frequency_spectrum"
    display_name = "Phân tích phổ tần số hình ảnh (FFT)"
    target_axis: SignalAxis = "ai"
    default_weight = 0.20

    def analyze(self, ctx: ImageForensicsContext, thresholds: ForensicsThresholds) -> SignalOutcome:
        h, w = ctx.rgb_array.shape[:2]
        if min(h, w) < max(thresholds.min_signal_dim, 48):
            return SignalOutcome(
                signal=SignalResult(
                    signal_name=self.signal_name,
                    display_name=self.display_name,
                    target_axis=self.target_axis,
                    value=None,
                    weight=self.default_weight,
                    status="n/a",
                    evidence="Ảnh có kích thước quá nhỏ để phân tích phổ tần số chi tiết.",
                    details={"width": w, "height": h},
                )
            )

        max_2d_z, max_rad_z, hf_ratio, band_bins = _analyze_2d_spectrum(ctx.rgb_array)
        # Natural camera photos typically have 4th-largest off-axis 2D spike Z ~ 2.0-3.5;
        # periodic upsampling grids produce conjugate-symmetric spikes with Z >= 6.5+
        spike_2d_score = float(np.clip((max_2d_z - 5.0) / 4.5, 0.0, 1.0))
        radial_score = float(
            np.clip(
                (max_rad_z - 3.2) / max(thresholds.freq_peak_zscore_trigger * 2.0, 1.0),
                0.0,
                1.0,
            )
        )
        dropoff_score = float(np.clip((0.46 - hf_ratio) / 0.30, 0.0, 1.0))
        peak_combined = max(spike_2d_score, radial_score)
        score = float(np.clip(0.85 * peak_combined + 0.15 * dropoff_score, 0.0, 1.0))

        limitations = [
            "Phân tích phổ tần số có thể bị ảnh hưởng khi ảnh bị thu phóng mạnh, "
            "nén JPEG chất lượng thấp hoặc là ảnh chụp màn hình."
        ]
        if score >= 0.60:
            evidence = (
                "Phổ tần số của ảnh xuất hiện các đỉnh lặp bất thường ở dải chi tiết mịn — "
                "dấu hiệu thường gặp ở ảnh sinh từ mô hình AI hoặc phóng to bằng thuật toán."
            )
        elif score >= 0.35:
            evidence = (
                "Phổ tần số có độ lệch nhẹ ở vùng chi tiết cao, "
                "chưa đủ rõ ràng để kết luận riêng lẻ."
            )
        else:
            evidence = (
                "Phân bố phổ tần số suy giảm tự nhiên từ chi tiết lớn đến nhỏ, "
                "chưa thấy đỉnh lặp bất thường."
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
                    "max_2d_spike_zscore": round(max_2d_z, 4),
                    "max_radial_peak_zscore": round(max_rad_z, 4),
                    "high_to_mid_freq_ratio": round(hf_ratio, 4),
                    "spectrum_bins": band_bins,
                },
                limitations=limitations,
            )
        )
