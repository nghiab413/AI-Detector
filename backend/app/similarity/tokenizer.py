"""Vietnamese-preserving Unicode NFC normalization, exclusion & word tokenizer."""

import bisect
import re
import unicodedata
from dataclasses import dataclass

MAX_TEXT_CHARS = 500_000

# Linear non-backtracking word pattern matching Unicode letters & digits (keeps Vietnamese accents).
_WORD_RE = re.compile(r"[^\W_]+(?:['\u2019-][^\W_]+)*", re.UNICODE)

# Bounded quote regex (max 1800 chars, single quote depth, linear scan).
_QUOTE_RE = re.compile(r'(?:"[^"\n]{4,1800}"|“[^”\n]{4,1800}”|«[^»\n]{4,1800}»)')

_REF_HEADER_RE = re.compile(
    r"(?im)^[ \t]*(?:#{1,3}[ \t]*)?(?:\d+(?:\.\d+)*\.?[ \t]+)?"
    r"(?:tài liệu tham khảo|danh mục tài liệu tham khảo|references|bibliography|works cited)"
    r"[ \t]*:?[ \t]*$"
)


@dataclass(frozen=True, slots=True)
class Token:
    """Normalized word token mapped back to exact UTF-8 string character offsets."""

    text: str
    char_start: int
    char_end: int
    excluded: bool = False


@dataclass(frozen=True, slots=True)
class TokenizedDocument:
    """Normalized text and indexed countable tokens preserving Vietnamese diacritics."""

    sanitized_text: str
    all_tokens: tuple[Token, ...]
    countable_tokens: tuple[Token, ...]

    @property
    def countable_count(self) -> int:
        return len(self.countable_tokens)


def normalize_document_text(raw: str, *, max_chars: int = MAX_TEXT_CHARS) -> str:
    """Normalize text to Unicode NFC while stripping format/control characters deterministically."""
    clipped = raw[:max_chars]
    nfc = unicodedata.normalize("NFC", clipped)
    out: list[str] = []
    for ch in nfc:
        if ch in ("\n", "\t", " "):
            out.append(ch)
            continue
        if ch == "\r":
            continue
        cat = unicodedata.category(ch)
        if cat.startswith("C"):
            continue
        out.append(ch)
    return "".join(out)


def _find_reference_cutoff(text: str) -> int | None:
    if len(text) < 80:
        return None
    min_pos = int(len(text) * 0.5)
    for match in _REF_HEADER_RE.finditer(text):
        if match.start() >= min_pos:
            return match.start()
    return None


def _build_exclusion_intervals(
    text: str, *, exclude_quotes: bool, exclude_references: bool
) -> tuple[list[int], list[int]]:
    intervals: list[tuple[int, int]] = []
    if exclude_quotes:
        for match in _QUOTE_RE.finditer(text):
            intervals.append((match.start(), match.end()))
    if exclude_references:
        ref_start = _find_reference_cutoff(text)
        if ref_start is not None:
            intervals.append((ref_start, len(text)))
    if not intervals:
        return [], []
    intervals.sort()
    merged: list[tuple[int, int]] = [intervals[0]]
    for start, end in intervals[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return [s for s, _ in merged], [e for _, e in merged]


def _in_excluded_interval(start: int, end: int, starts: list[int], ends: list[int]) -> bool:
    if not starts:
        return False
    idx = bisect.bisect_right(starts, start) - 1
    if idx < 0:
        return False
    return start >= starts[idx] and end <= ends[idx]


def tokenize_vietnamese_document(
    raw_text: str,
    *,
    exclude_quotes: bool = False,
    exclude_references: bool = False,
    max_chars: int = MAX_TEXT_CHARS,
) -> TokenizedDocument:
    """Tokenize sanitized NFC text with exact offsets & optional quote/reference exclusions."""
    sanitized = normalize_document_text(raw_text, max_chars=max_chars)
    ex_starts, ex_ends = _build_exclusion_intervals(
        sanitized,
        exclude_quotes=exclude_quotes,
        exclude_references=exclude_references,
    )
    all_tokens: list[Token] = []
    countable_tokens: list[Token] = []
    for match in _WORD_RE.finditer(sanitized):
        c_start, c_end = match.span()
        word_norm = match.group(0).lower()
        is_excluded = _in_excluded_interval(c_start, c_end, ex_starts, ex_ends)
        tok = Token(text=word_norm, char_start=c_start, char_end=c_end, excluded=is_excluded)
        all_tokens.append(tok)
        if not is_excluded:
            countable_tokens.append(tok)
    return TokenizedDocument(
        sanitized_text=sanitized,
        all_tokens=tuple(all_tokens),
        countable_tokens=tuple(countable_tokens),
    )
