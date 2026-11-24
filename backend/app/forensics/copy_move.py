"""Copy-move forgery detection via deterministic ORB keypoints and translation clustering."""

import io
from collections import defaultdict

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
_MAX_HAMMING_DIST = 32
_BIN_SIZE_PX = 8


def _find_copy_move_clusters(
    rgb: NDArray[np.uint8], thresholds: ForensicsThresholds
) -> tuple[list[tuple[tuple[int, int], tuple[int, int]]], int]:
    """Detect consistent spatially-separated ORB keypoint displacement clusters."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    orb = cv2.ORB_create(  # type: ignore[attr-defined]
        nfeatures=thresholds.copy_move_max_features,
        scaleFactor=1.2,
        nlevels=8,
        fastThreshold=12,
    )
    keypoints, descriptors = orb.detectAndCompute(gray, None)
    if descriptors is None or len(keypoints) < 16:
        return [], len(keypoints) if keypoints else 0

    h, w = gray.shape[:2]
    min_dist = max(20.0, float(min(h, w)) * thresholds.copy_move_min_distance_ratio)
    matcher = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=False)
    k_val = min(4, len(keypoints))
    raw_matches = matcher.knnMatch(descriptors, descriptors, k=k_val)

    bins: dict[tuple[int, int], list[tuple[tuple[int, int], tuple[int, int]]]] = defaultdict(list)
    seen_pairs: set[tuple[int, int]] = set()
    for group in raw_matches:
        for m in group:
            q_idx, t_idx = int(m.queryIdx), int(m.trainIdx)
            if q_idx == t_idx or m.distance > _MAX_HAMMING_DIST:
                continue
            pair_key = (min(q_idx, t_idx), max(q_idx, t_idx))
            if pair_key in seen_pairs:
                continue
            seen_pairs.add(pair_key)

            x1, y1 = keypoints[pair_key[0]].pt
            x2, y2 = keypoints[pair_key[1]].pt
            dx, dy = x2 - x1, y2 - y1
            if (dx * dx + dy * dy) ** 0.5 < min_dist:
                continue
            if dx < 0 or (dx == 0 and dy < 0):
                dx, dy = -dx, -dy
                pt_a, pt_b = (round(x2), round(y2)), (round(x1), round(y1))
            else:
                pt_a, pt_b = (round(x1), round(y1)), (round(x2), round(y2))

            bin_key = (round(dx / _BIN_SIZE_PX), round(dy / _BIN_SIZE_PX))
            bins[bin_key].append((pt_a, pt_b))

    if not bins:
        return [], len(keypoints)

    best_cluster = max(bins.values(), key=len)
    return best_cluster, len(keypoints)


def _build_copy_move_overlay(
    rgb: NDArray[np.uint8], pairs: list[tuple[tuple[int, int], tuple[int, int]]]
) -> DerivedOverlay:
    """Draw matched cloned regions onto a copy of the image and encode as PNG."""
    canvas = rgb.copy()
    for pt_a, pt_b in pairs[:60]:
        cv2.line(canvas, pt_a, pt_b, (255, 80, 40), 2, lineType=cv2.LINE_AA)
        cv2.circle(canvas, pt_a, 5, (0, 220, 255), 2, lineType=cv2.LINE_AA)
        cv2.circle(canvas, pt_b, 5, (255, 220, 0), 2, lineType=cv2.LINE_AA)
    out_img = Image.fromarray(canvas, mode="RGB")
    if max(out_img.size) > _MAX_OVERLAY_DIM:
        out_img.thumbnail((_MAX_OVERLAY_DIM, _MAX_OVERLAY_DIM), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out_img.save(buf, format="PNG", optimize=True)
    return DerivedOverlay(
        kind="copy_move_overlay",
        label="Bản đồ vùng nghi nhân bản (Copy-Move)",
        filename="copy_move_overlay.png",
        png_bytes=buf.getvalue(),
        width=out_img.width,
        height=out_img.height,
    )


class CopyMoveSignal:
    """Detect duplicated/cloned regions using ORB keypoints and displacement clustering."""

    signal_name = "img_copy_move"
    display_name = "Phát hiện vùng nhân bản trong ảnh (Copy-Move)"
    target_axis: SignalAxis = "manipulation"
    default_weight = 0.18

    def analyze(self, ctx: ImageForensicsContext, thresholds: ForensicsThresholds) -> SignalOutcome:
        h, w = ctx.rgb_array.shape[:2]
        if min(h, w) < max(thresholds.min_signal_dim, 64):
            return SignalOutcome(
                signal=SignalResult(
                    signal_name=self.signal_name,
                    display_name=self.display_name,
                    target_axis=self.target_axis,
                    value=None,
                    weight=self.default_weight,
                    status="n/a",
                    evidence=(
                        "Ảnh có độ phân giải quá nhỏ để tìm vùng nhân bản bằng đặc trưng điểm."
                    ),
                    details={"width": w, "height": h},
                )
            )

        best_cluster, total_kp = _find_copy_move_clusters(ctx.rgb_array, thresholds)
        cluster_size = len(best_cluster)
        if total_kp < 16:
            return SignalOutcome(
                signal=SignalResult(
                    signal_name=self.signal_name,
                    display_name=self.display_name,
                    target_axis=self.target_axis,
                    value=None,
                    weight=self.default_weight,
                    status="n/a",
                    evidence=(
                        "Ảnh quá phẳng hoặc ít chi tiết góc cạnh nên không đủ "
                        "điểm đặc trưng để kiểm tra nhân bản."
                    ),
                    details={"keypoints": total_kp, "largest_cluster": 0},
                )
            )

        min_cluster = thresholds.copy_move_min_cluster
        if cluster_size < min_cluster:
            score = round(min(0.25, (cluster_size / max(min_cluster, 1)) * 0.25), 4)
            return SignalOutcome(
                signal=SignalResult(
                    signal_name=self.signal_name,
                    display_name=self.display_name,
                    target_axis=self.target_axis,
                    value=score,
                    weight=self.default_weight,
                    status="ok",
                    evidence=(
                        "Không phát hiện cụm vùng ảnh bị sao chép và dán đè đáng kể trong ảnh."
                    ),
                    details={"keypoints": total_kp, "largest_cluster": cluster_size},
                )
            )

        score = float(np.clip(0.55 + (cluster_size - min_cluster) / 25.0, 0.55, 0.96))
        overlay = _build_copy_move_overlay(ctx.rgb_array, best_cluster)
        return SignalOutcome(
            signal=SignalResult(
                signal_name=self.signal_name,
                display_name=self.display_name,
                target_axis=self.target_axis,
                value=round(score, 4),
                weight=self.default_weight,
                status="ok",
                evidence=(
                    f"Phát hiện cụm {cluster_size} cặp chi tiết giống nhau dịch chuyển "
                    "đồng hướng ở hai vị trí khác nhau — dấu hiệu mạnh của thao tác nhân bản "
                    "(lưu ý: họa tiết lặp tự nhiên như gạch lát cũng có thể gây trùng khớp)."
                ),
                details={
                    "keypoints": total_kp,
                    "largest_cluster": cluster_size,
                    "has_overlay": True,
                },
                limitations=[
                    "Các họa tiết lặp tự nhiên (gạch lát, cửa sổ, hàng rào) "
                    "có thể gây trùng khớp tương tự nhân bản vùng."
                ],
            ),
            overlay=overlay,
        )
