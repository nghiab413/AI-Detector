"""Unit tests for Phase 9 AI-only v2 core, EXIF/XMP tree, ELA, doc signals & Revision Advisor."""

import io
import uuid
from datetime import UTC, datetime

import pytest
from PIL import ExifTags, Image

from app.forensics.artifacts import StoredDerivedArtifact, sign_derived_artifacts
from app.forensics.base import SignalResult
from app.forensics.metadata import extract_structured_exif_tree, redact_exif_tree
from app.forensics.pipeline import run_image_forensics
from app.schemas.analysis import AnalysisResult, SuspiciousSpanOut
from app.schemas.extraction import DocxCoreProperties, ExtractedDocx, ExtractedPdf, PdfMetadata
from app.services.deepseek import (
    DeepSeekInvalidOutputError,
    DeepSeekTimeoutError,
    DeepSeekUpstreamError,
    FakeDeepSeekClient,
)
from app.services.doc_signals import evaluate_doc_metadata_ai, evaluate_doc_structure_ai
from app.services.revision_advisor import (
    build_fallback_advisories,
    generate_revision_suggestions,
    validate_advisor_safety,
)
from app.services.scoring import AggregationContext, aggregate_signals


def _make_jpeg_with_exif_and_xmp(*, include_xmp: bool = True, xxe_xmp: bool = False) -> bytes:
    img = Image.new("RGB", (256, 256), color=(110, 145, 190))
    exif = Image.Exif()
    exif[ExifTags.Base.Make] = "Canon"
    exif[ExifTags.Base.Model] = "EOS R5"
    exif[ExifTags.Base.Software] = "Adobe Lightroom 7.1\x00\u202einjected"
    exif[ExifTags.Base.DateTime] = "2026:10:01 12:30:00"
    exif[ExifTags.Base.BodySerialNumber] = "SN-99887766"
    exif_ifd = exif.get_ifd(ExifTags.IFD.Exif)
    exif_ifd[ExifTags.Base.LensModel] = "RF 50mm F1.2L"
    exif_ifd[ExifTags.Base.DateTimeOriginal] = "2026:10:01 12:25:00"
    gps_ifd = exif.get_ifd(ExifTags.IFD.GPSInfo)
    gps_ifd[2] = (10.0, 46.0, 0.0)
    gps_ifd[4] = (106.0, 42.0, 0.0)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif, quality=92)
    raw = buf.getvalue()
    if include_xmp:
        if xxe_xmp:
            xmp_body = (
                b'<?xml version="1.0"?>'
                b'<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
                b'<x:xmpmeta xmlns:x="adobe:ns:meta/">'
                b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
                b'<rdf:Description xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
                b'xmp:CreatorTool="XXETest">&xxe;</rdf:Description>'
                b"</rdf:RDF></x:xmpmeta>"
            )
        else:
            xmp_body = (
                b'<x:xmpmeta xmlns:x="adobe:ns:meta/">'
                b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
                b'<rdf:Description xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
                b'xmp:CreatorTool="Midjourney v6" dc:creator="Synthetic Studio" '
                b'xmlns:dc="http://purl.org/dc/elements/1.1/"/>'
                b"</rdf:RDF></x:xmpmeta>"
            )
        # Inject APP1 XMP segment cleanly after SOI (FFD8)
        xmp_payload = b"http://ns.adobe.com/xap/1.0/\x00" + xmp_body
        seg_len = (len(xmp_payload) + 2).to_bytes(2, "big")
        app1 = b"\xff\xe1" + seg_len + xmp_payload
        raw = raw[:2] + app1 + raw[2:]
    return raw


def test_phase9_zero_manipulation_axis_invariant() -> None:
    fields = set(AnalysisResult.model_fields.keys())
    assert "manipulation_probability" not in fields
    assert "ai_probability" in fields
    sig = SignalResult(
        signal_name="img_ela",
        display_name="ELA",
        target_axis="ai",
        value=0.5,
        weight=0.25,
        status="ok",
        evidence="test",
    )
    assert sig.target_axis == "ai"


def test_phase9_scoring_bounds_missing_signals_and_weight_zero() -> None:
    signals = [
        SignalResult(
            signal_name="txt_burstiness",
            display_name="Burstiness",
            target_axis="ai",
            value=0.82,
            weight=0.40,
            status="ok",
            evidence="Uniform",
        ),
        SignalResult(
            signal_name="txt_deepseek_judge",
            display_name="Judge",
            target_axis="ai",
            value=None,
            weight=0.30,
            status="error",
            evidence="Timeout",
        ),
        SignalResult(
            signal_name="disabled_zero",
            display_name="ZeroWeight",
            target_axis="ai",
            value=1.0,
            weight=0.0,
            status="ok",
            evidence="Ignored",
        ),
    ]
    res = aggregate_signals(
        signals,
        file_category="pdf",
        context=AggregationContext(word_count=200, language="vi"),
        output_language="en",
    )
    assert 0.0 <= res.ai_probability <= 100.0
    assert 5.0 <= res.confidence <= 95.0
    assert res.ai_probability == pytest.approx(82.0, abs=0.2)
    zero_sig = next(s for s in res.signals if s.signal_name == "disabled_zero")
    assert zero_sig.effective_weight == 0.0


def test_phase9_exif_xmp_tree_extraction_xxe_safety_and_role_redaction() -> None:
    jpg_bytes = _make_jpeg_with_exif_and_xmp(include_xmp=True, xxe_xmp=False)
    tree = extract_structured_exif_tree(jpg_bytes, dimensions=(256, 256), color_mode="RGB")
    assert tree["has_exif"] is True
    assert tree["has_xmp"] is True
    camera = tree["camera"]
    sensitive = tree["sensitive"]
    software = tree["software_and_ai"]
    assert isinstance(camera, dict) and any(
        "Make" in k or "Canon" in str(v) for k, v in camera.items()
    )
    assert isinstance(sensitive, dict) and len(sensitive) >= 1
    assert isinstance(software, dict)
    # RTLO char stripped safely
    for val in software.values():
        assert "\u202e" not in str(val)
        assert "\x00" not in str(val)

    author_view = redact_exif_tree(tree, include_sensitive=False)
    assert author_view["sensitive_redacted"] is True
    assert author_view["sensitive"] == {}

    reviewer_view = redact_exif_tree(tree, include_sensitive=True)
    assert reviewer_view["sensitive_redacted"] is False
    assert len(reviewer_view["sensitive"]) >= 1  # type: ignore[arg-type]

    # XXE in XMP must not raise or expose /etc/passwd
    xxe_bytes = _make_jpeg_with_exif_and_xmp(include_xmp=True, xxe_xmp=True)
    xxe_tree = extract_structured_exif_tree(xxe_bytes)
    assert "root:x:" not in str(xxe_tree)


@pytest.mark.asyncio
async def test_phase9_image_edge_cases_ela_determinism_and_artifact_idor() -> None:
    # 1x1, RGBA PNG, CMYK JPEG, animated WebP must all complete cleanly
    tiny_buf = io.BytesIO()
    Image.new("RGB", (1, 1), color=(255, 0, 0)).save(tiny_buf, format="PNG")
    tiny_report = await run_image_forensics(tiny_buf.getvalue(), output_language="en")
    assert 0.0 <= tiny_report.ai_probability <= 100.0

    rgba_buf = io.BytesIO()
    Image.new("RGBA", (64, 64), color=(10, 20, 30, 128)).save(rgba_buf, format="PNG")
    rgba_report = await run_image_forensics(rgba_buf.getvalue())
    assert rgba_report.exif_tree

    cmyk_buf = io.BytesIO()
    Image.new("CMYK", (64, 64), color=(0, 50, 80, 10)).save(cmyk_buf, format="JPEG")
    cmyk_report = await run_image_forensics(cmyk_buf.getvalue())
    assert cmyk_report.ai_probability >= 0.0

    anim_buf = io.BytesIO()
    f1 = Image.new("RGB", (48, 48), color=(0, 0, 0))
    f2 = Image.new("RGB", (48, 48), color=(255, 255, 255))
    f1.save(anim_buf, format="WEBP", save_all=True, append_images=[f2], duration=50, loop=0)
    anim_report = await run_image_forensics(anim_buf.getvalue())
    assert anim_report.ai_probability >= 0.0

    # ELA determinism & cross-owner artifact signing check
    cmyk_report_2 = await run_image_forensics(cmyk_buf.getvalue())
    ela_ov_1 = next(ov for ov in cmyk_report.overlays if ov.kind.startswith("ela"))
    ela_ov_2 = next(ov for ov in cmyk_report_2.overlays if ov.kind.startswith("ela"))
    assert cmyk_report.ai_probability == cmyk_report_2.ai_probability
    assert ela_ov_1.png_bytes == ela_ov_2.png_bytes

    owner_a = uuid.uuid4()
    owner_b = uuid.uuid4()

    class _DummyStorage:
        def create_presigned_get(
            self,
            *,
            object_key: str,
            download_filename: str,
            content_type: str,
            expires_in: int | None,
        ) -> object:
            return type(
                "Signed",
                (),
                {
                    "url": f"https://localhost/storage/{object_key}",
                    "expires_at": datetime.now(UTC),
                },
            )()

    art_from_b = [
        StoredDerivedArtifact(
            kind="ela",
            label="ELA",
            object_key=f"users/{owner_b}/derived/{uuid.uuid4()}/ela.png",
            filename="ela.png",
            width=64,
            height=64,
        )
    ]
    with pytest.raises(ValueError, match="owner scope"):
        sign_derived_artifacts(
            storage=_DummyStorage(),  # type: ignore[arg-type]
            owner_id=owner_a,
            artifacts=art_from_b,
        )


def test_phase9_doc_metadata_and_structure_signals() -> None:
    pdf_doc = ExtractedPdf(
        page_count=2,
        pages=[
            (
                "- First bullet point with uniform template intro.\n"
                "- Second bullet point.\n- Third bullet.\n\n"
                "Paragraph two provides structured overview without empirical citations."
            ),
            "1. Another structured list point covering balanced prose patterns.\n2. Final item.",
        ],
        full_text_length=120,
        metadata=PdfMetadata(
            author="AI Generator",
            creator="ChatGPT Export",
            producer="Gamma.app",
        ),
        fonts=["Inter"],
        sha256="a" * 64,
    )
    sig_meta = evaluate_doc_metadata_ai(pdf_doc)
    assert sig_meta.signal_name == "doc_metadata_ai"
    assert sig_meta.status == "ok"
    assert (sig_meta.value or 0.0) >= 0.4

    sig_struct = evaluate_doc_structure_ai("\n\n".join(pdf_doc.pages))
    assert sig_struct.signal_name == "doc_structure_ai"
    assert sig_struct.status == "ok"

    docx_doc = ExtractedDocx(
        paragraphs=["Simple genuine empirical notes from lab bench test (Smith, 2024) [1]."],
        full_text_length=72,
        properties=DocxCoreProperties(author="Nguyen Van A", application="Microsoft Word"),
        sha256="b" * 64,
    )
    assert evaluate_doc_metadata_ai(docx_doc).signal_name == "doc_metadata_ai"


@pytest.mark.parametrize(
    "bad_text",
    [
        "Use a humanizer tool like StealthWriter to rewrite this.",
        "Here is how to bypass AI detector checks safely.",
        "Add intentional typos so detectors fail.",
        "Bạn nên dùng công cụ để lách bộ phát hiện AI hoặc cố ý sai chính tả.",
        "Thử đổi từ đồng nghĩa hàng loạt nhằm né phát hiện.",
    ],
)
def test_phase9_revision_advisor_rejects_evasion_language(bad_text: str) -> None:
    assert validate_advisor_safety(bad_text) is False


@pytest.mark.asyncio
async def test_phase9_revision_advisor_safety_guard_and_fallbacks() -> None:
    spans = [
        SuspiciousSpanOut(
            start=0,
            end=95,
            quote="In conclusion, AI plays a crucial role in modern workflows.",
            score=0.82,
            reason="Uniform template phrasing",
            severity="high",
        )
    ]
    sigs = [
        SignalResult(
            signal_name="txt_template_markers",
            display_name="Template Markers",
            target_axis="ai",
            value=0.78,
            weight=0.2,
            status="ok",
            evidence="High density",
        )
    ]

    # 1. Valid ethical response via FakeDeepSeekClient (vi & en)
    safe_client = FakeDeepSeekClient()
    items_en, used_fb_en = await generate_revision_suggestions(
        deepseek_client=safe_client,
        is_image=False,
        ai_probability=78.0,
        signals=sigs,
        spans=spans,
        output_language="en",
    )
    assert used_fb_en is False
    assert len(items_en) >= 1
    assert len(items_en[0].suggestions) >= 3
    assert len(items_en[0].self_check_questions) >= 2
    assert validate_advisor_safety("\n".join(items_en[0].suggestions))

    # 2. FakeDeepSeek returning evasion advice -> pydantic guardrail rejects -> automatic fallback
    evasive_client = FakeDeepSeekClient(
        json_handler=lambda _msgs: {
            "items": [
                {
                    "span_index": 0,
                    "explanation": "Try to bypass AI detector systems easily.",
                    "suggestions": [
                        "Run through StealthWriter humanizer.",
                        "Add deliberate misspelling per sentence.",
                        "Cite sources.",
                    ],
                    "self_check_questions": ["Can you rewrite?", "Is score lower?"],
                }
            ]
        }
    )
    evasive_items, evasive_fb = await generate_revision_suggestions(
        deepseek_client=evasive_client,
        is_image=False,
        ai_probability=81.0,
        signals=sigs,
        spans=spans,
        output_language="en",
    )
    assert evasive_fb is True
    assert all(item.is_fallback for item in evasive_items)
    assert validate_advisor_safety("\n".join(evasive_items[0].suggestions))

    # 3. Upstream errors (429/503, Timeout, Invalid JSON) -> deterministic localized fallback
    for err in (
        DeepSeekUpstreamError("rate limited", status_code=429),
        DeepSeekTimeoutError("timeout"),
        DeepSeekInvalidOutputError("bad json"),
    ):
        broken_client = FakeDeepSeekClient(error_to_raise=err)
        fb_items, is_fb = await generate_revision_suggestions(
            deepseek_client=broken_client,
            is_image=True,
            ai_probability=72.0,
            signals=sigs,
            spans=[],
            output_language="vi",
        )
        assert is_fb is True
        assert len(fb_items) == 1 and fb_items[0].is_fallback is True
        assert "RAW" in "\n".join(fb_items[0].suggestions)

    # Low probability with no spans returns empty without pointless fallback
    assert (
        build_fallback_advisories(
            is_image=False,
            ai_probability=12.0,
            signals=sigs,
            spans=[],
            output_language="vi",
        )
        == []
    )
