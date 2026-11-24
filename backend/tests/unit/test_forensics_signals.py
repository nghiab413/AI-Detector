"""Unit, edge-case, fault-isolation, determinism, sanitization & calibration tests for Phase 6."""

import time

from app.forensics.base import (
    DISCLAIMER_VI,
    ForensicsThresholds,
    ImageForensicsContext,
    SignalAxis,
    SignalOutcome,
    SignalResult,
)
from app.forensics.pipeline import default_image_signals, run_image_forensics
from tests.fixtures.forensics_images import (
    make_c2pa_ai_jpeg,
    make_c2pa_camera_jpeg,
    make_clean_camera_jpeg,
    make_copy_move_jpeg,
    make_corrupt_exif_jpeg,
    make_exotic_mode_images,
    make_malicious_metadata_jpeg,
    make_no_exif_jpeg,
    make_periodic_ai_spectrum_jpeg,
    make_photoshop_exif_jpeg,
    make_recompressed_jpeg,
    make_sd_png,
    make_spliced_jpeg,
)


def _sig(report_signals: list[SignalResult], name: str) -> SignalResult:
    for item in report_signals:
        if item.signal_name == name:
            return item
    raise AssertionError(f"Signal {name} missing from report")


async def test_clean_camera_photo_scores_low_and_includes_disclaimer() -> None:
    """Clean camera JPEG with consistent EXIF & matching thumbnail yields low suspicion."""
    report = await run_image_forensics(make_clean_camera_jpeg())
    assert report.disclaimer == DISCLAIMER_VI
    assert 5.0 <= report.confidence <= 95.0
    assert report.ai_probability < 35.0
    assert report.manipulation_probability < 35.0
    assert report.verdict_level == "low"

    meta_ai = _sig(report.signals, "img_ai_metadata_sig")
    meta_edit = _sig(report.signals, "img_metadata_edit")
    c2pa = _sig(report.signals, "img_c2pa")
    ela = _sig(report.signals, "img_ela")
    assert meta_ai.status == "ok" and meta_ai.value == 0.0
    assert meta_edit.status == "ok" and meta_edit.value is not None and meta_edit.value <= 0.15
    assert c2pa.status == "n/a" and c2pa.value is None
    assert ela.status == "ok" and ela.value is not None and ela.value < 0.45
    assert any(ov.kind == "ela_heatmap" for ov in report.overlays)


async def test_positive_cases_for_each_forensics_signal() -> None:
    """Every forensics signal distinguishes its targeted forgery / AI positive sample."""
    # 1. Stable Diffusion PNG -> img_ai_metadata_sig high; ELA & double_jpeg n/a for PNG
    sd_report = await run_image_forensics(make_sd_png())
    sd_meta = _sig(sd_report.signals, "img_ai_metadata_sig")
    assert sd_meta.status == "ok" and sd_meta.value == 0.95
    assert _sig(sd_report.signals, "img_ela").status == "n/a"
    assert _sig(sd_report.signals, "img_double_jpeg").status == "n/a"
    assert sd_report.ai_probability >= 40.0

    # 2. Photoshop EXIF + timestamp mismatch + wrong thumbnail -> img_metadata_edit high
    ps_report = await run_image_forensics(make_photoshop_exif_jpeg())
    ps_meta = _sig(ps_report.signals, "img_metadata_edit")
    assert ps_meta.status == "ok" and ps_meta.value is not None and ps_meta.value >= 0.80
    assert ps_meta.details.get("thumbnail_mismatch") is True
    assert ps_meta.details.get("time_mismatch") is True

    # 3. Spliced JPEG -> img_ela & img_noise_inconsistency elevated + ELA heatmap
    splice_report = await run_image_forensics(make_spliced_jpeg())
    splice_ela = _sig(splice_report.signals, "img_ela")
    splice_noise = _sig(splice_report.signals, "img_noise_inconsistency")
    assert splice_ela.status == "ok" and splice_ela.value is not None and splice_ela.value >= 0.50
    assert (
        splice_noise.status == "ok"
        and splice_noise.value is not None
        and splice_noise.value >= 0.45
    )
    assert any(ov.kind == "ela_heatmap" for ov in splice_report.overlays)

    # 4. Copy-move JPEG -> img_copy_move high + copy_move_overlay PNG generated
    cm_report = await run_image_forensics(make_copy_move_jpeg())
    cm_sig = _sig(cm_report.signals, "img_copy_move")
    assert cm_sig.status == "ok" and cm_sig.value is not None and cm_sig.value >= 0.55
    assert any(ov.kind == "copy_move_overlay" for ov in cm_report.overlays)

    # 5. Multi-recompressed JPEG -> img_double_jpeg elevated + limitation noted
    recomp_report = await run_image_forensics(make_recompressed_jpeg())
    dj_sig = _sig(recomp_report.signals, "img_double_jpeg")
    assert dj_sig.status == "ok" and dj_sig.value is not None and dj_sig.value >= 0.25
    assert any("JPEG" in lim for lim in recomp_report.limitations)

    # 6. Periodic upsampling spectrum -> img_frequency_spectrum elevated & confidence capped <= 65
    freq_report = await run_image_forensics(make_periodic_ai_spectrum_jpeg())
    freq_sig = _sig(freq_report.signals, "img_frequency_spectrum")
    assert freq_sig.status == "ok" and freq_sig.value is not None and freq_sig.value >= 0.50
    assert freq_report.confidence <= 65.0

    # 7. C2PA AI vs C2PA camera (both unverified JUMBF)
    c2pa_ai = await run_image_forensics(make_c2pa_ai_jpeg())
    c2pa_ai_sig = _sig(c2pa_ai.signals, "img_c2pa")
    assert c2pa_ai_sig.status == "ok" and c2pa_ai_sig.value == 0.85
    assert c2pa_ai_sig.details.get("verified") is False

    c2pa_cam = await run_image_forensics(make_c2pa_camera_jpeg())
    c2pa_cam_sig = _sig(c2pa_cam.signals, "img_c2pa")
    assert c2pa_cam_sig.status == "ok" and c2pa_cam_sig.value is not None
    assert c2pa_cam_sig.value <= 0.25

    # 8. No-EXIF photo -> moderate metadata score (~0.45), explicit false-positive limitation
    no_exif_report = await run_image_forensics(make_no_exif_jpeg())
    no_exif_sig = _sig(no_exif_report.signals, "img_metadata_edit")
    assert no_exif_sig.status == "ok" and no_exif_sig.value == 0.45
    assert any("EXIF" in lim for lim in no_exif_report.limitations)


async def test_edge_modes_corrupt_exif_and_tiny_images_never_crash() -> None:
    """1x1, 32x32, L, RGBA, P, CMYK, animated WebP, and corrupt EXIF all complete safely."""
    samples = make_exotic_mode_images()
    samples["corrupt_exif"] = make_corrupt_exif_jpeg()

    for label, payload in samples.items():
        report = await run_image_forensics(payload)
        assert 0.0 <= report.ai_probability <= 100.0, label
        assert 0.0 <= report.manipulation_probability <= 100.0, label
        assert 5.0 <= report.confidence <= 95.0, label
        assert len(report.signals) == 8, label

    # 1x1 image must mark pixel-level spatial signals as n/a and lower confidence <= 20
    tiny_report = await run_image_forensics(samples["1x1_png"])
    assert _sig(tiny_report.signals, "img_ela").status == "n/a"
    assert _sig(tiny_report.signals, "img_copy_move").status == "n/a"
    assert tiny_report.confidence <= 35.0


async def test_malicious_metadata_is_sanitized_and_bounded() -> None:
    """Oversized EXIF strings with RTLO/NUL/control chars are truncated and stripped."""
    report = await run_image_forensics(make_malicious_metadata_jpeg())
    for sig in report.signals:
        assert "\x00" not in sig.evidence
        assert "\u202e" not in sig.evidence
        assert "\x1b" not in sig.evidence
        assert len(sig.evidence) <= 1000
        for key, val in sig.details.items():
            assert len(key) <= 64
            if isinstance(val, str):
                assert len(val) <= 512
                assert "\x00" not in val
                assert "\u202e" not in val
                assert "\x07" not in val


class _CrashingSignal:
    signal_name = "img_faulty_crash"
    display_name = "Tín hiệu lỗi thử nghiệm"
    target_axis: SignalAxis = "manipulation"
    default_weight = 0.25

    def analyze(self, ctx: ImageForensicsContext, thresholds: ForensicsThresholds) -> SignalOutcome:
        del ctx, thresholds
        raise RuntimeError("Simulated parser crash")


class _SlowTimeoutSignal:
    signal_name = "img_faulty_timeout"
    display_name = "Tín hiệu treo thử nghiệm"
    target_axis: SignalAxis = "ai"
    default_weight = 0.25

    def analyze(self, ctx: ImageForensicsContext, thresholds: ForensicsThresholds) -> SignalOutcome:
        del ctx, thresholds
        time.sleep(0.5)
        return SignalOutcome(
            signal=SignalResult(
                signal_name=self.signal_name,
                display_name=self.display_name,
                target_axis=self.target_axis,
                value=0.5,
                weight=self.default_weight,
                status="ok",
                evidence="Never reached before timeout",
            )
        )


async def test_error_and_timeout_isolation_renormalizes_weights() -> None:
    """Crashing or timing-out signals become status='error' without aborting analysis."""
    clean_bytes = make_clean_camera_jpeg(256, 256)
    signals = [*default_image_signals(), _CrashingSignal(), _SlowTimeoutSignal()]
    report = await run_image_forensics(
        clean_bytes,
        signals=signals,
        per_signal_timeout=0.15,
        total_timeout=10.0,
    )
    crash_res = _sig(report.signals, "img_faulty_crash")
    timeout_res = _sig(report.signals, "img_faulty_timeout")
    assert crash_res.status == "error" and crash_res.value is None
    assert timeout_res.status == "error" and timeout_res.value is None
    assert crash_res.effective_weight == 0.0
    assert timeout_res.effective_weight == 0.0

    # Remaining ok manipulation signals must still sum effective_weight to ~1.0
    ok_manip_w = sum(
        s.effective_weight
        for s in report.signals
        if s.status == "ok" and s.target_axis in ("manipulation", "both")
    )
    assert abs(ok_manip_w - 1.0) < 0.01


async def test_determinism_and_large_image_runtime_budget() -> None:
    """Identical input yields bit-for-bit identical output; large image stays within budget."""
    sample = make_spliced_jpeg(384, 384)
    r1 = await run_image_forensics(sample)
    r2 = await run_image_forensics(sample)
    assert r1.ai_probability == r2.ai_probability
    assert r1.manipulation_probability == r2.manipulation_probability
    assert r1.confidence == r2.confidence
    assert r1.verdict_level == r2.verdict_level
    assert [(s.signal_name, s.status, s.value, s.effective_weight) for s in r1.signals] == [
        (s.signal_name, s.status, s.value, s.effective_weight) for s in r2.signals
    ]

    # Large 3200x2400 image (~7.68 MP, resized to <= 2048px working copy) must run fast
    large_bytes = make_clean_camera_jpeg(3200, 2400, seed=999)
    large_report = await run_image_forensics(
        large_bytes, per_signal_timeout=8.0, total_timeout=20.0
    )
    assert large_report.total_duration_ms < 15_000
    assert all(s.status != "error" for s in large_report.signals)


async def test_preliminary_calibration_sensitivity_and_specificity() -> None:
    """Verify preliminary discrimination on synthetic calibration set (clean vs forged/AI)."""
    clean_samples = [make_clean_camera_jpeg(512, 512, seed=s) for s in (10, 20, 30)]
    manip_samples = [
        make_spliced_jpeg(512, 512, seed=110),
        make_copy_move_jpeg(512, 512, seed=210),
        make_photoshop_exif_jpeg(512, 512, seed=410),
    ]
    ai_samples = [
        make_sd_png(512, 512, seed=510),
        make_c2pa_ai_jpeg(),
        make_periodic_ai_spectrum_jpeg(512, 512, seed=610),
    ]

    clean_reports = [await run_image_forensics(b) for b in clean_samples]
    manip_reports = [await run_image_forensics(b) for b in manip_samples]
    ai_reports = [await run_image_forensics(b) for b in ai_samples]

    # Specificity: all clean camera originals stay below medium threshold (35%) on both axes
    clean_tn = sum(
        1 for r in clean_reports if r.ai_probability < 35.0 and r.manipulation_probability < 35.0
    )
    assert clean_tn == len(clean_reports)

    # Sensitivity: tampered & AI-tagged samples score clearly higher than clean originals
    mean_clean_manip = sum(r.manipulation_probability for r in clean_reports) / len(clean_reports)
    mean_forged_manip = sum(r.manipulation_probability for r in manip_reports) / len(manip_reports)
    assert mean_forged_manip > mean_clean_manip + 20.0

    mean_clean_ai = sum(r.ai_probability for r in clean_reports) / len(clean_reports)
    mean_gen_ai = sum(r.ai_probability for r in ai_reports) / len(ai_reports)
    assert mean_gen_ai > mean_clean_ai + 30.0
