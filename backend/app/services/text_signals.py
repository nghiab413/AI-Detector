"""Local Vietnamese & English statistical text detection signals (Phase 7)."""

import math
import re
from collections import Counter
from dataclasses import dataclass

from langdetect import DetectorFactory, LangDetectException, detect

from app.forensics.base import SignalResult

DetectorFactory.seed = 0

_MAX_ANALYSIS_CHARS = 250_000
_WORD_RE = re.compile(r"[^\W\d_]+(?:['\u2019-][^\W\d_]+)*", re.UNICODE)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+|\n{2,}")
_VI_DIACRITIC_RE = re.compile(
    r"[ăâđêôơưàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ]",
    re.IGNORECASE,
)
_BULLET_LINE_RE = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+\S+", re.MULTILINE)

_VI_TEMPLATE_MARKERS: tuple[str, ...] = (
    "tóm lại",
    "bên cạnh đó",
    "đóng vai trò quan trọng",
    "đóng một vai trò quan trọng",
    "một cách toàn diện",
    "trong bối cảnh hiện nay",
    "tuy nhiên, cần lưu ý rằng",
    "nhìn chung",
    "từ đó có thể thấy",
    "góp phần quan trọng",
    "không chỉ dừng lại ở",
    "có thể nói rằng",
    "đáng chú ý là",
    "qua đó cho thấy",
    "một yếu tố then chốt",
)

_EN_TEMPLATE_MARKERS: tuple[str, ...] = (
    "delve",
    "in conclusion",
    "furthermore",
    "moreover",
    "it is important to note",
    "plays a crucial role",
    "comprehensive overview",
    "in today's fast-paced world",
    "navigating the complexities",
    "tapestry",
    "testament to",
    "on the other hand",
    "in summary",
    "underscores the importance",
    "fostering a sense of",
)


@dataclass(frozen=True, slots=True)
class LocalTextAnalysis:
    """Bundle of local statistical text signals and language/length metrics."""

    language: str
    word_count: int
    sentence_count: int
    signals: list[SignalResult]


def detect_language(text: str) -> str:
    """Deterministically detect text language (prioritizing vi/en; 'unknown' if < 50 letters)."""
    sample = text[:10_000].strip()
    alpha_count = sum(1 for ch in sample if ch.isalpha())
    if alpha_count < 50:
        return "unknown"

    vi_hits = len(_VI_DIACRITIC_RE.findall(sample))
    try:
        detected = str(detect(sample)).lower()
    except LangDetectException:
        detected = "unknown"

    if vi_hits >= 8 and detected != "vi":
        return "mixed" if detected == "en" else "vi"
    if detected == "vi" and vi_hits == 0:
        return "en"
    return detected


def tokenize_words(text: str) -> list[str]:
    """Extract lowercase Unicode alphabetic word tokens (Vietnamese & English aware)."""
    return [m.group(0).lower() for m in _WORD_RE.finditer(text[:_MAX_ANALYSIS_CHARS])]


def split_sentences(text: str) -> list[str]:
    """Split text into non-empty sentences with >= 2 word tokens."""
    raw_parts = _SENTENCE_SPLIT_RE.split(text[:_MAX_ANALYSIS_CHARS].strip())
    sentences: list[str] = []
    for part in raw_parts:
        stripped = part.strip()
        if stripped and len(_WORD_RE.findall(stripped)) >= 2:
            sentences.append(stripped)
    return sentences


def _compute_mtld(words: list[str], *, ttr_threshold: float = 0.72) -> float:
    """Compute bidirectional Measure of Textual Lexical Diversity (MTLD)."""
    if len(words) < 20:
        return 0.0

    def _one_pass(seq: list[str]) -> float:
        factors = 0.0
        seen: set[str] = set()
        token_count = 0
        for tok in seq:
            seen.add(tok)
            token_count += 1
            if (len(seen) / token_count) <= ttr_threshold:
                factors += 1.0
                seen.clear()
                token_count = 0
        if token_count > 0:
            ttr = len(seen) / token_count
            if ttr < 1.0:
                factors += (1.0 - ttr) / (1.0 - ttr_threshold)
        return len(seq) / max(factors, 1.0)

    return 0.5 * (_one_pass(words) + _one_pass(list(reversed(words))))


def _signal_burstiness(sentences: list[str], word_count: int) -> SignalResult:
    name = "txt_burstiness"
    display = "Độ biến thiên độ dài câu (Burstiness)"
    weight = 0.18
    if word_count < 100 or len(sentences) < 4:
        return SignalResult(
            signal_name=name,
            display_name=display,
            target_axis="ai",
            value=None,
            weight=weight,
            status="n/a",
            evidence=(
                "Văn bản quá ngắn (dưới 100 từ hoặc dưới 4 câu) nên không đủ "
                "dữ liệu đo độ biến thiên cấu trúc câu."
            ),
            details={"word_count": word_count, "sentence_count": len(sentences)},
        )

    lengths = [len(_WORD_RE.findall(s)) for s in sentences]
    mean_len = sum(lengths) / len(lengths)
    var = sum((x - mean_len) ** 2 for x in lengths) / len(lengths)
    cv = math.sqrt(var) / max(mean_len, 1.0)

    # Human prose typically has sentence-length CV ~ 0.45-0.85;
    # uniform LLM prose frequently clusters around CV ~ 0.10-0.32.
    score = max(0.0, min(1.0, (0.55 - cv) / 0.42))
    limitations = [
        "Văn bản hành chính, pháp lý hoặc báo cáo kỹ thuật của con người "
        "cũng thường có độ dài câu khá đều nhau."
    ]
    if score >= 0.60:
        evidence = (
            "Độ dài các câu trong văn bản khá đều đặn, ít có sự thay đổi nhịp điệu "
            "giữa câu ngắn và câu dài — đặc trưng hay gặp ở văn bản sinh tự động."
        )
    elif score >= 0.35:
        evidence = "Độ dài câu có mức biến thiên trung bình, chưa cho thấy khác biệt rõ rệt."
    else:
        evidence = "Các câu có độ dài biến thiên tự nhiên (xen kẽ câu ngắn và câu dài)."

    return SignalResult(
        signal_name=name,
        display_name=display,
        target_axis="ai",
        value=round(score, 4),
        weight=weight,
        status="ok",
        evidence=evidence,
        details={
            "sentence_count": len(sentences),
            "mean_sentence_words": round(mean_len, 2),
            "length_cv": round(cv, 4),
        },
        limitations=limitations,
    )


def _signal_lexical_diversity(words: list[str]) -> SignalResult:
    name = "txt_lexical_diversity"
    display = "Độ đa dạng từ vựng (MTLD / Root-TTR)"
    weight = 0.15
    n = len(words)
    if n < 100:
        return SignalResult(
            signal_name=name,
            display_name=display,
            target_axis="ai",
            value=None,
            weight=weight,
            status="n/a",
            evidence="Văn bản dưới 100 từ nên không đủ mẫu để đo độ đa dạng từ vựng.",
            details={"word_count": n},
        )

    unique = len(set(words))
    root_ttr = unique / math.sqrt(n)
    mtld = _compute_mtld(words[:4000])

    # Very repetitive/constrained lexical band raises suspicion modestly
    mtld_part = max(0.0, min(1.0, (58.0 - mtld) / 38.0))
    rttr_part = max(0.0, min(1.0, (9.0 - root_ttr) / 4.5))
    score = max(0.0, min(1.0, 0.60 * mtld_part + 0.40 * rttr_part))

    limitations = [
        "Bài viết lặp lại thuật ngữ chuyên ngành hoặc do người không phải bản ngữ viết "
        "có thể cho độ đa dạng từ vựng thấp tự nhiên."
    ]
    if score >= 0.60:
        evidence = "Mức độ đa dạng từ vựng tương đối hẹp và lặp lại đều theo chiều dài văn bản."
    else:
        evidence = (
            "Độ đa dạng từ vựng nằm trong vùng tự nhiên, chưa thấy hiện tượng phẳng bất thường."
        )

    return SignalResult(
        signal_name=name,
        display_name=display,
        target_axis="ai",
        value=round(score, 4),
        weight=weight,
        status="ok",
        evidence=evidence,
        details={
            "word_count": n,
            "unique_words": unique,
            "root_ttr": round(root_ttr, 4),
            "mtld": round(mtld, 2),
        },
        limitations=limitations,
    )


def _signal_structural_repetition(
    text: str, words: list[str], sentences: list[str]
) -> SignalResult:
    name = "txt_structural_repetition"
    display = "Mức độ lặp cấu trúc & khung câu"
    weight = 0.15
    n = len(words)
    if n < 100:
        return SignalResult(
            signal_name=name,
            display_name=display,
            target_axis="ai",
            value=None,
            weight=weight,
            status="n/a",
            evidence="Văn bản dưới 100 từ nên chưa đủ để thống kê mức độ lặp cấu trúc.",
            details={"word_count": n},
        )

    trigrams = [tuple(words[i : i + 3]) for i in range(n - 2)]
    tri_counts = Counter(trigrams)
    repeated_tri = sum(c - 1 for c in tri_counts.values() if c >= 2)
    tri_rep_rate = repeated_tri / max(len(trigrams), 1)

    openers = [
        " ".join(_WORD_RE.findall(s)[:2]).lower()
        for s in sentences
        if len(_WORD_RE.findall(s)) >= 2
    ]
    opener_counts = Counter(openers)
    repeated_openers = sum(c - 1 for c in opener_counts.values() if c >= 2)
    opener_rep_rate = repeated_openers / max(len(openers), 1)

    bullet_count = len(_BULLET_LINE_RE.findall(text[:_MAX_ANALYSIS_CHARS]))
    bullet_density = bullet_count / max(len(sentences), 1)

    tri_score = max(0.0, min(1.0, (tri_rep_rate - 0.03) / 0.16))
    opener_score = max(0.0, min(1.0, (opener_rep_rate - 0.08) / 0.35))
    bullet_bonus = max(0.0, min(0.20, (bullet_density - 0.25) * 0.5))
    score = max(0.0, min(1.0, 0.50 * tri_score + 0.40 * opener_score + bullet_bonus))

    limitations = ["Hợp đồng, biểu mẫu chuẩn hóa hoặc giáo trình liệt kê có cấu trúc lặp tự nhiên."]
    if score >= 0.55:
        evidence = (
            "Văn bản có nhiều cụm từ 3 chữ, cách mở đầu câu hoặc cấu trúc liệt kê lặp lại "
            "đối xứng khá cao."
        )
    else:
        evidence = "Cấu trúc câu và cụm từ diễn đạt tương đối đa dạng, ít lặp khung câu khuôn mẫu."

    return SignalResult(
        signal_name=name,
        display_name=display,
        target_axis="ai",
        value=round(score, 4),
        weight=weight,
        status="ok",
        evidence=evidence,
        details={
            "trigram_repeat_rate": round(tri_rep_rate, 4),
            "opener_repeat_rate": round(opener_rep_rate, 4),
            "bullet_lines": bullet_count,
        },
        limitations=limitations,
    )


def _signal_template_markers(text: str, word_count: int, language: str) -> SignalResult:
    name = "txt_template_markers"
    display = "Mật độ cụm từ nối khuôn mẫu"
    weight = 0.12
    if word_count < 50:
        return SignalResult(
            signal_name=name,
            display_name=display,
            target_axis="ai",
            value=None,
            weight=weight,
            status="n/a",
            evidence="Văn bản quá ngắn (dưới 50 từ) để đánh giá tần suất từ nối khuôn mẫu.",
            details={"word_count": word_count, "language": language},
        )

    lowered = text[:_MAX_ANALYSIS_CHARS].lower()
    markers = (
        _VI_TEMPLATE_MARKERS
        if language == "vi"
        else (
            _EN_TEMPLATE_MARKERS
            if language == "en"
            else _VI_TEMPLATE_MARKERS + _EN_TEMPLATE_MARKERS
        )
    )
    matched: list[str] = []
    total_hits = 0
    for phrase in markers:
        cnt = lowered.count(phrase)
        if cnt > 0:
            matched.append(phrase)
            total_hits += cnt

    per_300_words = (total_hits * 300.0) / max(word_count, 1)
    score = max(0.0, min(1.0, per_300_words / 4.0))
    limitations = [
        "Người viết học thuật hoặc báo cáo trang trọng cũng thường dùng các cụm từ nối chuẩn mực."
    ]
    if matched and score >= 0.45:
        sample_str = ", ".join(f"'{m}'" for m in matched[:4])
        evidence = (
            f"Xuất hiện mật độ cao các cụm từ chuyển ý khuôn mẫu hay gặp ở AI ({sample_str})."
        )
    else:
        evidence = "Không phát hiện mật độ bất thường các cụm từ chuyển ý khuôn mẫu."

    return SignalResult(
        signal_name=name,
        display_name=display,
        target_axis="ai",
        value=round(score, 4),
        weight=weight,
        status="ok",
        evidence=evidence,
        details={
            "language": language,
            "marker_hits": total_hits,
            "matched_markers": matched[:8],
            "hits_per_300_words": round(per_300_words, 2),
        },
        limitations=limitations,
    )


def analyze_local_text(text: str) -> LocalTextAnalysis:
    """Run all 4 deterministic local statistical text signals (supports vi/en/mixed)."""
    language = detect_language(text)
    words = tokenize_words(text)
    sentences = split_sentences(text)
    word_count = len(words)

    signals = [
        _signal_burstiness(sentences, word_count),
        _signal_lexical_diversity(words),
        _signal_structural_repetition(text, words, sentences),
        _signal_template_markers(text, word_count, language),
    ]
    return LocalTextAnalysis(
        language=language,
        word_count=word_count,
        sentence_count=len(sentences),
        signals=signals,
    )
