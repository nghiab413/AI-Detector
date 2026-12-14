"""Seed-and-extend span alignment, gap merging & union similarity scoring."""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from app.similarity.tokenizer import Token, TokenizedDocument
from app.similarity.winnowing import SHINGLE_K, compute_shingle_hashes

MIN_MATCH_TOKENS = 8
MAX_SPAN_GAP_TOKENS = 3
_MAX_SEED_POSITIONS_PER_HASH = 64
_MAX_SNIPPET_CHARS = 320


@dataclass(frozen=True, slots=True)
class AlignedSpan:
    """Contiguous matched span mapping submitted text offsets to source text offsets."""

    source_start: int
    source_end: int
    target_start: int
    target_end: int
    snippet: str
    target_snippet: str
    word_count: int
    token_start: int
    token_end: int


@dataclass(frozen=True, slots=True)
class CandidateMatchResult:
    """Result of exact token alignment between a submission and one candidate source."""

    matched_word_count: int
    similarity_percent: float
    match_type: Literal["text_exact", "text_winnowing"]
    matched_spans: list[AlignedSpan]
    covered_token_indices: set[int]


def _extend_from_seed(
    src_words: list[str],
    tgt_words: list[str],
    *,
    s_idx: int,
    t_idx: int,
    k: int,
) -> tuple[int, int, int, int]:
    """Extend matching k-shingle backward and forward until mismatch."""
    s_left, t_left = s_idx, t_idx
    while s_left > 0 and t_left > 0 and src_words[s_left - 1] == tgt_words[t_left - 1]:
        s_left -= 1
        t_left -= 1

    s_right, t_right = s_idx + k, t_idx + k
    n_src, n_tgt = len(src_words), len(tgt_words)
    while s_right < n_src and t_right < n_tgt and src_words[s_right] == tgt_words[t_right]:
        s_right += 1
        t_right += 1
    return s_left, s_right, t_left, t_right


def _merge_seed_segments(
    segments: list[tuple[int, int, int, int]],
    *,
    max_gap: int,
) -> list[tuple[int, int, int, int]]:
    if not segments:
        return []
    ordered = sorted(segments)
    merged: list[tuple[int, int, int, int]] = [ordered[0]]
    for s0, s1, t0, t1 in ordered[1:]:
        ps0, ps1, pt0, pt1 = merged[-1]
        if s0 <= ps1 + max_gap and t0 >= pt0 and t0 <= pt1 + max_gap and (s1 > ps1 or t1 > pt1):
            merged[-1] = (ps0, max(ps1, s1), min(pt0, t0), max(pt1, t1))
        elif s0 == ps0 and s1 == ps1 and t0 == pt0 and t1 == pt1:
            continue
        elif s0 >= ps0 and s1 <= ps1:
            continue
        else:
            merged.append((s0, s1, t0, t1))
    return merged


def _clip_snippet(text: str, start: int, end: int) -> str:
    raw = text[start:end].strip()
    if len(raw) <= _MAX_SNIPPET_CHARS:
        return raw
    return f"{raw[: _MAX_SNIPPET_CHARS - 1].rstrip()}…"


def align_candidate_tokens(
    source_doc: TokenizedDocument,
    target_doc: TokenizedDocument,
    *,
    k: int = SHINGLE_K,
    min_match_tokens: int = MIN_MATCH_TOKENS,
    max_gap_tokens: int = MAX_SPAN_GAP_TOKENS,
) -> CandidateMatchResult | None:
    """Align contiguous token overlaps between source submission and candidate source."""
    src_tokens: tuple[Token, ...] = source_doc.countable_tokens
    tgt_tokens: tuple[Token, ...] = target_doc.countable_tokens
    n_src, n_tgt = len(src_tokens), len(tgt_tokens)
    if n_src < k or n_tgt < k:
        return None

    effective_min = 5 if n_src < 12 else min_match_tokens
    src_words = [t.text for t in src_tokens]
    tgt_words = [t.text for t in tgt_tokens]

    tgt_index: dict[int, list[int]] = defaultdict(list)
    for t_off, hv in enumerate(compute_shingle_hashes(tgt_words, k=k)):
        bucket = tgt_index[hv]
        if len(bucket) < _MAX_SEED_POSITIONS_PER_HASH:
            bucket.append(t_off)

    raw_segments: list[tuple[int, int, int, int]] = []
    covered_diags: set[tuple[int, int]] = set()

    for s_off, hv in enumerate(compute_shingle_hashes(src_words, k=k)):
        t_positions = tgt_index.get(hv)
        if not t_positions:
            continue
        src_slice = src_words[s_off : s_off + k]
        for t_off in t_positions:
            if (s_off, t_off) in covered_diags:
                continue
            if tgt_words[t_off : t_off + k] != src_slice:
                continue
            s0, s1, t0, t1 = _extend_from_seed(src_words, tgt_words, s_idx=s_off, t_idx=t_off, k=k)
            for step in range(s1 - s0):
                covered_diags.add((s0 + step, t0 + step))
            raw_segments.append((s0, s1, t0, t1))

    if not raw_segments:
        return None

    merged = _merge_seed_segments(raw_segments, max_gap=max_gap_tokens)
    spans: list[AlignedSpan] = []
    covered_source_tokens: set[int] = set()

    for s0, s1, t0, t1 in merged:
        exact_tokens = 0
        # Count matching tokens inside merged span conservatively
        if (s1 - s0) < effective_min:
            continue
        for pos in range(s0, s1):
            if pos not in covered_source_tokens:
                exact_tokens += 1
        span_len = s1 - s0
        if span_len < effective_min or exact_tokens == 0:
            continue
        covered_source_tokens.update(range(s0, s1))
        src_char_start = src_tokens[s0].char_start
        src_char_end = src_tokens[s1 - 1].char_end
        tgt_char_start = tgt_tokens[t0].char_start
        tgt_char_end = tgt_tokens[t1 - 1].char_end
        spans.append(
            AlignedSpan(
                source_start=src_char_start,
                source_end=src_char_end,
                target_start=tgt_char_start,
                target_end=tgt_char_end,
                snippet=_clip_snippet(source_doc.sanitized_text, src_char_start, src_char_end),
                target_snippet=_clip_snippet(
                    target_doc.sanitized_text, tgt_char_start, tgt_char_end
                ),
                word_count=span_len,
                token_start=s0,
                token_end=s1,
            )
        )

    if not spans or not covered_source_tokens:
        return None

    matched_words = len(covered_source_tokens)
    pct = round(min(100.0, (matched_words / n_src) * 100.0), 2)
    match_type: Literal["text_exact", "text_winnowing"] = (
        "text_exact" if pct >= 98.0 and len(spans) == 1 else "text_winnowing"
    )
    return CandidateMatchResult(
        matched_word_count=matched_words,
        similarity_percent=pct,
        match_type=match_type,
        matched_spans=spans,
        covered_token_indices=covered_source_tokens,
    )


def compute_union_similarity_score(
    covered_sets: Sequence[Iterable[int]],
    total_countable_tokens: int,
) -> tuple[float, int]:
    """Union matched source token indices across all matches without double counting."""
    if total_countable_tokens <= 0:
        return 0.0, 0
    union_tokens: set[int] = set()
    for token_set in covered_sets:
        union_tokens.update(token_set)
    matched_count = len(union_tokens)
    score = round(min(100.0, (matched_count / total_countable_tokens) * 100.0), 2)
    return score, matched_count


def subtract_template_tokens(
    match: CandidateMatchResult,
    *,
    excluded_tokens: set[int],
    total_countable_tokens: int,
    min_remaining: int = SHINGLE_K,
) -> CandidateMatchResult | None:
    """Remove boilerplate/template token indices from a candidate match.

    Returns `None` if fewer than `min_remaining` non-template tokens remain.
    """
    if not excluded_tokens:
        return match
    remaining = match.covered_token_indices - excluded_tokens
    if len(remaining) < min_remaining:
        return None

    filtered_spans: list[AlignedSpan] = []
    for sp in match.matched_spans:
        span_non_template = sum(
            1 for pos in range(sp.token_start, sp.token_end) if pos not in excluded_tokens
        )
        if span_non_template >= min_remaining:
            filtered_spans.append(sp)

    if not filtered_spans:
        return None

    matched_words = len(remaining)
    denom = max(1, total_countable_tokens)
    pct = round(min(100.0, (matched_words / denom) * 100.0), 2)
    match_type: Literal["text_exact", "text_winnowing"] = (
        "text_exact" if pct >= 98.0 and len(filtered_spans) == 1 else "text_winnowing"
    )
    return CandidateMatchResult(
        matched_word_count=matched_words,
        similarity_percent=pct,
        match_type=match_type,
        matched_spans=filtered_spans,
        covered_token_indices=remaining,
    )
