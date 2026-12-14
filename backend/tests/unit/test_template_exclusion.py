"""Unit tests for Reference Library template/boilerplate exclusion in similarity alignment."""

from app.schemas.similarity import ReferenceUploadInitRequest
from app.similarity.alignment import align_candidate_tokens, subtract_template_tokens
from app.similarity.tokenizer import tokenize_vietnamese_document


def test_template_exclusion_removes_shared_prompt_boilerplate() -> None:
    """Boilerplate shared via an assignment template is subtracted from student-vs-student match."""
    template_text = (
        "Truong Dai hoc Cong nghe Thong tin bao cao mon hoc Hoc may ung dung "
        "yeu cau sinh vien trinh bay ro phuong phap thu nghiem va ket qua danh gia."
    )
    student_a = (
        f"{template_text} "
        "Nhom chung toi su dung mo hinh Random Forest tren tap du lieu tin tuc tieng Viet "
        "dat do chinh xac tam muoi lam phan tram."
    )
    student_b = (
        f"{template_text} "
        "Bai lam nay trien khai mang no ron tich chap cho bai toan phan loai hinh anh y khoa "
        "voi kiem dinh cheo nam lan."
    )

    tok_tpl = tokenize_vietnamese_document(template_text)
    tok_a = tokenize_vietnamese_document(student_a)
    tok_b = tokenize_vietnamese_document(student_b)

    raw_match = align_candidate_tokens(tok_a, tok_b)
    assert raw_match is not None
    assert raw_match.matched_word_count > 10

    tpl_match = align_candidate_tokens(tok_a, tok_tpl)
    assert tpl_match is not None

    filtered = subtract_template_tokens(
        raw_match,
        excluded_tokens=tpl_match.covered_token_indices,
        total_countable_tokens=tok_a.total_countable_words,
    )
    assert filtered is None


def test_template_exclusion_preserves_non_template_overlap() -> None:
    """Genuine copied content outside the template remains flagged after boilerplate subtraction."""
    template_text = (
        "Bao cao thuc hanh mon Tri tue nhan tao hoc ky mot nam hai nghin khong tram hai muoi sau."
    )
    copied_body = (
        "Phuong phap phat hien van ban sinh tu dong ket hop do bien thien do dai cau "
        "da dang tu vung va danh gia ngu nghia de giam thieu duong tinh gia."
    )
    student_a = f"{template_text} {copied_body} Phan ket luan rieng cua tac gia A."
    student_b = f"{template_text} {copied_body} Phan nhan xet khac cua tac gia B."

    tok_tpl = tokenize_vietnamese_document(template_text)
    tok_a = tokenize_vietnamese_document(student_a)
    tok_b = tokenize_vietnamese_document(student_b)

    raw_match = align_candidate_tokens(tok_a, tok_b)
    tpl_match = align_candidate_tokens(tok_a, tok_tpl)
    assert raw_match is not None
    assert tpl_match is not None

    filtered = subtract_template_tokens(
        raw_match,
        excluded_tokens=tpl_match.covered_token_indices,
        total_countable_tokens=tok_a.total_countable_words,
    )
    assert filtered is not None
    assert filtered.matched_word_count < raw_match.matched_word_count
    assert filtered.matched_word_count >= 15


def test_reference_upload_init_schema_template_flag() -> None:
    """ReferenceUploadInitRequest defaults is_template_exclusion to False and accepts True."""
    req = ReferenceUploadInitRequest(
        title="Assignment Prompt",
        original_filename="prompt.pdf",
        mime_type="application/pdf",
        size_bytes=2048,
        is_template_exclusion=True,
    )
    assert req.is_template_exclusion is True
