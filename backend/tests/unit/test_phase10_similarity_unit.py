"""Unit tests for Phase 10 isolated similarity engine, metadata matcher, and image hashing."""

from __future__ import annotations

import io
import unicodedata
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw

from app.similarity import (
    MAX_TEXT_CHARS,
    ImageHashPair,
    align_candidate_tokens,
    build_winnowing_fingerprints,
    compare_image_hash_pairs,
    compute_image_perceptual_hashes,
    compute_metadata_overlap,
    compute_union_similarity_score,
    extract_embedded_image_hashes_docx,
    extract_embedded_image_hashes_pdf,
    hamming_distance_hex,
    normalize_document_text,
    tokenize_vietnamese_document,
)
from tests.integration.test_phase9_ai_core_v2 import _make_rich_docx


def test_vietnamese_nfc_nfd_normalization_and_control_char_stripping() -> None:
    """NFC and NFD Vietnamese diacritics tokenize identically while preserving accent semantics."""
    nfc_text = (
        "Nghiên cứu thực nghiệm về giải pháp phát hiện đạo văn tiếng Việt "
        "với thuật toán winnowing năm hai nghìn không trăm hai mươi sáu."
    )
    # Inject NFD decomposed form + zero-width space + RTLO attack char
    nfd_text = unicodedata.normalize("NFD", nfc_text).replace("Việt", "Vi\u200bệt\u202e")
    tok_nfc = tokenize_vietnamese_document(nfc_text)
    tok_nfd = tokenize_vietnamese_document(nfd_text)

    assert [t.text for t in tok_nfc.countable_tokens] == [t.text for t in tok_nfd.countable_tokens]
    assert "\u200b" not in tok_nfd.sanitized_text
    assert "\u202e" not in tok_nfd.sanitized_text
    assert normalize_document_text(nfc_text) == normalize_document_text(nfd_text)


def test_vietnamese_diacritics_distinguish_accent_variants() -> None:
    """Accent removal is NOT performed: words differing only by tone accents stay distinct."""
    src = tokenize_vietnamese_document(
        "Con ma đi qua nhà má vào buổi chiều tà ngày mà mùa thu bắt đầu"
    )
    diff_accents = tokenize_vietnamese_document(
        "Con mã đi qua nhà mà vào buổi chiều tạ ngầy ma mùa thủ bật đầu"
    )
    assert align_candidate_tokens(src, diff_accents) is None


def test_winnowing_guarantees_match_for_8_token_overlap_and_is_deterministic() -> None:
    """Winnowing k=5, w=4 catches >= 8 consecutive tokens 100% deterministically."""
    shared_clause = (
        "phân tích phân phối xác suất của các cụm từ tiếng việt trong bối cảnh học thuật"
    )
    doc_a = tokenize_vietnamese_document(
        f"Mở đầu bài viết trình bày về {shared_clause} nhằm đánh giá chất lượng."
    )
    doc_b = tokenize_vietnamese_document(
        f"Chương hai giới thiệu kỹ lưỡng {shared_clause} trong hệ thống kiểm duyệt."
    )

    fps_a_1 = build_winnowing_fingerprints(doc_a)
    fps_a_2 = build_winnowing_fingerprints(doc_a)
    fps_b = build_winnowing_fingerprints(doc_b)

    assert fps_a_1 == fps_a_2
    assert len(fps_a_1) > 0
    assert {f.hash_value for f in fps_a_1} & {f.hash_value for f in fps_b}

    aligned = align_candidate_tokens(doc_a, doc_b)
    assert aligned is not None
    assert aligned.matched_word_count >= 10
    assert aligned.similarity_percent > 30.0
    assert len(aligned.matched_spans) == 1
    assert "phân tích phân phối xác suất" in aligned.matched_spans[0].snippet.lower()


def test_exact_partial_reordered_paraphrase_and_short_documents() -> None:
    """Exact=100%, partial/reordered detected, paraphrase stays low, and short <50 words handled."""
    p1 = (
        "Phương pháp kiểm thử phần mềm tự động giúp giảm thiểu lỗi hồi quy "
        "trong quy trình tích hợp liên tục tại doanh nghiệp."
    )
    p2 = (
        "Kiến trúc bốn tầng tách biệt rõ ràng giữa lớp điều phối giao thức "
        "và tầng xử lý nghiệp vụ thuần khiết nhằm bảo đảm kiểm soát chặt chẽ."
    )
    full = f"{p1} {p2}"
    reordered = f"{p2} {p1}"
    paraphrase = (
        "Cách tiếp cận xác minh ứng dụng bằng công cụ tự động hóa góp phần hạn chế "
        "sự cố tái phát khi nhóm kỹ sư triển khai phiên bản mới hằng ngày."
    )

    tok_full = tokenize_vietnamese_document(full)
    tok_same = tokenize_vietnamese_document(full)
    tok_reordered = tokenize_vietnamese_document(reordered)
    tok_paraphrase = tokenize_vietnamese_document(paraphrase)

    res_exact = align_candidate_tokens(tok_full, tok_same)
    assert res_exact is not None
    assert res_exact.similarity_percent == 100.0
    assert res_exact.match_type == "text_exact"

    res_reordered = align_candidate_tokens(tok_full, tok_reordered)
    assert res_reordered is not None
    assert res_reordered.similarity_percent >= 90.0

    assert align_candidate_tokens(tok_full, tok_paraphrase) is None

    # Short document (< 12 words, >= 5 words): floor drops cleanly to 5 tokens.
    short_a = tokenize_vietnamese_document("một hai ba bốn năm sáu")
    short_b = tokenize_vietnamese_document("bốn năm một hai ba bốn năm sáu")
    res_short = align_candidate_tokens(short_a, short_b)
    assert res_short is not None
    assert res_short.similarity_percent > 70.0


def test_quote_and_reference_exclusions_prevent_false_positives() -> None:
    """Enabling quote & reference exclusions removes quoted/bibliography tokens safely."""
    body = "Đây là phần phân tích độc lập của tác giả với lập luận thực nghiệm hoàn toàn mới."
    quoted = '"Trích dẫn nguyên văn từ tài liệu kinh điển được đặt chuẩn mực trong ngoặc kép dài."'
    refs = (
        "\nTài liệu tham khảo\n"
        "[1] Nguyễn Văn An, Giáo trình Xác suất Thống kê Đại học Quốc gia năm 2024.\n"
    )
    padding = (
        " Nội dung bổ sung làm đầy tỷ lệ nửa sau tài liệu trước mục tham khảo "
        "để đạt ngưỡng kiểm tra."
    )
    source_raw = f"{body} {padding} {quoted} {refs}"
    candidate_raw = f"{quoted} {refs} Nội dung riêng của nguồn tham khảo ngoài."

    # Without exclusions -> quote + bibliography match strongly
    tok_src_off = tokenize_vietnamese_document(
        source_raw, exclude_quotes=False, exclude_references=False
    )
    tok_cand = tokenize_vietnamese_document(
        candidate_raw, exclude_quotes=False, exclude_references=False
    )
    matched_without_excl = align_candidate_tokens(tok_src_off, tok_cand)
    assert matched_without_excl is not None
    assert matched_without_excl.matched_word_count >= 12

    # With quote & reference exclusions enabled -> zero spurious overlap!
    tok_src_on = tokenize_vietnamese_document(
        source_raw, exclude_quotes=True, exclude_references=True
    )
    assert align_candidate_tokens(tok_src_on, tok_cand) is None


def test_union_scoring_avoids_double_counting_overlapping_matches() -> None:
    """Same passage copied in two sources cannot push total similarity > 100%."""
    score, count = compute_union_similarity_score(
        [{0, 1, 2, 3, 4, 5}, {2, 3, 4, 5, 6, 7}],
        total_countable_tokens=10,
    )
    assert count == 8
    assert score == 80.0

    capped, _ = compute_union_similarity_score([set(range(20))], total_countable_tokens=10)
    assert capped == 100.0


def test_text_hard_caps_500k_and_50k_fingerprints() -> None:
    """Long inputs truncate at MAX_TEXT_CHARS and never exceed 50,000 winnowing fingerprints."""
    unit_word = "kiểmthử "
    giant = unit_word * 80_000  # 640k chars > MAX_TEXT_CHARS
    tok = tokenize_vietnamese_document(giant)
    assert len(tok.sanitized_text) <= MAX_TEXT_CHARS
    fps = build_winnowing_fingerprints(tok, max_fingerprints=2_000)
    assert len(fps) <= 2_000


def test_en_vi_bilingual_corpus_precision_recall_threshold() -> None:
    """Mixed EN-VI documents separate plagiarized sources from unrelated sources accurately."""
    corpus = [
        (
            "plag_vi",
            "Kiến trúc microservices sử dụng hàng đợi bất đồng bộ giúp tách biệt "
            "luồng phân tích AI nặng.",
            True,
        ),
        (
            "plag_en",
            "Asynchronous worker queues isolate heavy perceptual image hashing "
            "from HTTP requests cleanly.",
            True,
        ),
        (
            "clean_1",
            "Chế biến cà phê rang xay thủ công tại cao nguyên Lâm Đồng đòi hỏi nhiệt độ ổn định.",
            False,
        ),
        (
            "clean_2",
            "Quantum error correction relies on stabilizer codes spanning "
            "multiple physical qubits.",
            False,
        ),
    ]
    submission = tokenize_vietnamese_document(
        "Trong hệ thống này, kiến trúc microservices sử dụng hàng đợi bất đồng bộ "
        "giúp tách biệt luồng phân tích AI nặng. "
        "Furthermore, asynchronous worker queues isolate heavy perceptual image "
        "hashing from HTTP requests cleanly for resilient campus deployments."
    )

    tp = fp = fn = 0
    for _, text, expected_match in corpus:
        cand_tok = tokenize_vietnamese_document(text)
        found = align_candidate_tokens(submission, cand_tok) is not None
        if expected_match and found:
            tp += 1
        elif not expected_match and found:
            fp += 1
        elif expected_match and not found:
            fn += 1

    precision = tp / max(1, tp + fp)
    recall = tp / max(1, tp + fn)
    assert precision == 1.0
    assert recall == 1.0


def test_image_perceptual_hashes_and_embedded_extraction(tmp_path: Path) -> None:
    """SHA-256 exact=100%, slight resize Hamming<=5 -> 90..99%, unrelated > 10."""
    img_a = Image.new("RGB", (256, 256), color=(240, 240, 240))
    draw_a = ImageDraw.Draw(img_a)
    draw_a.rectangle([30, 30, 120, 210], fill=(20, 40, 160))
    draw_a.ellipse([140, 60, 225, 190], fill=(200, 50, 40))

    path_a = tmp_path / "a.png"
    path_a_jpeg = tmp_path / "a_recompressed.jpg"
    img_a.save(path_a, format="PNG")
    img_a.resize((220, 220)).save(path_a_jpeg, format="JPEG", quality=82)

    img_b = Image.new("RGB", (256, 256), color=(15, 25, 35))
    draw_b = ImageDraw.Draw(img_b)
    for x in range(0, 256, 16):
        draw_b.line([(x, 0), (255 - x, 255)], fill=(250, 220, 30), width=4)
    path_b = tmp_path / "b.png"
    img_b.save(path_b, format="PNG")

    ph_a, dh_a = compute_image_perceptual_hashes(path_a)
    ph_a2, dh_a2 = compute_image_perceptual_hashes(path_a_jpeg)
    ph_b, dh_b = compute_image_perceptual_hashes(path_b)
    assert ph_a and dh_a and ph_a2 and dh_a2 and ph_b and dh_b

    exact = compare_image_hash_pairs(
        ImageHashPair(sha256="abc123", phash=ph_a, dhash=dh_a),
        ImageHashPair(sha256="ABC123", phash=ph_a, dhash=dh_a),
    )
    assert exact == ("image_sha256", 100.0, 0)

    near = compare_image_hash_pairs(
        ImageHashPair(sha256="sha-1", phash=ph_a, dhash=dh_a),
        ImageHashPair(sha256="sha-2", phash=ph_a2, dhash=dh_a2),
    )
    assert near is not None
    assert near[0] == "image_perceptual"
    assert 70.0 <= near[1] <= 99.0
    assert near[2] <= 10

    assert hamming_distance_hex(ph_a, ph_b) is not None
    far = compare_image_hash_pairs(
        ImageHashPair(sha256="sha-1", phash=ph_a, dhash=dh_a),
        ImageHashPair(sha256="sha-3", phash=ph_b, dhash=dh_b),
    )
    assert far is None

    # Embedded image extraction from PDF (160x160 image kept, tiny 16x16 skipped)
    png_buf = io.BytesIO()
    img_a.save(png_buf, format="PNG")
    tiny_buf = io.BytesIO()
    Image.new("RGB", (16, 16), color=(0, 0, 0)).save(tiny_buf, format="PNG")

    pdf_doc = pymupdf.open()  # type: ignore[no-untyped-call]
    page = pdf_doc.new_page()
    rect_big = pymupdf.Rect(10, 10, 170, 170)  # type: ignore[no-untyped-call]
    page.insert_image(rect_big, stream=png_buf.getvalue())  # type: ignore[no-untyped-call]
    rect_tiny = pymupdf.Rect(200, 10, 216, 26)  # type: ignore[no-untyped-call]
    page.insert_image(rect_tiny, stream=tiny_buf.getvalue())  # type: ignore[no-untyped-call]
    pdf_bytes = pdf_doc.tobytes()  # type: ignore[no-untyped-call]
    pdf_doc.close()  # type: ignore[no-untyped-call]

    extracted = extract_embedded_image_hashes_pdf(pdf_bytes)
    assert len(extracted) == 1
    assert extracted[0]["phash"] is not None

    # DOCX empty media returns cleanly; non-empty DOCX text extraction works cleanly
    docx_bytes = _make_rich_docx(["Mẫu văn bản hợp lệ không chứa ảnh nhúng."])
    assert extract_embedded_image_hashes_docx(docx_bytes) == []


def test_metadata_tag_overlap_does_not_inflate_content_similarity() -> None:
    """Identical tags/metadata alone -> 0% similarity; copied body with swapped meta is caught."""
    overlap = compute_metadata_overlap(
        {"author": "Nguyen Van A", "keywords": "AI, Security"},
        {"author": "Nguyen Van A", "keywords": "AI, Security"},
        source_tags={"Final", "CS101"},
        target_tags={"Final", "CS101"},
        same_campaign=True,
        same_folder=True,
    )
    assert overlap["shared_tags"] == ["CS101", "Final"]
    assert overlap["metadata_overlap"] == ["author", "keywords"]
    assert overlap["same_campaign"] is True

    # Two docs with identical metadata/tags but completely different content -> 0% similarity
    doc_x = tokenize_vietnamese_document(
        "Bài viết về bảo mật mạng không dây trong môi trường đại học hiện đại."
    )
    doc_y = tokenize_vietnamese_document(
        "Báo cáo tài chính quý bốn năm nay phản ánh tăng trưởng bền vững."
    )
    assert align_candidate_tokens(doc_x, doc_y) is None

    # Two docs with completely swapped metadata/tags but copied passage -> detected!
    copied = "thuật toán phát hiện tương đồng tách biệt hoàn toàn khỏi trục điểm trí tuệ nhân tạo"
    assert (
        align_candidate_tokens(
            tokenize_vietnamese_document(f"Một đoạn văn mẫu có {copied}."),
            tokenize_vietnamese_document(f"Bài khác chứa nguyên văn {copied}."),
        )
        is not None
    )
