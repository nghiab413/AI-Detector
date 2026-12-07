"""Shared untrusted filename and label sanitizers (blocks RTLO, control chars, traversal)."""

import re
import unicodedata

_BIDI_AND_CONTROL_CHARS = frozenset(
    {
        "\u200e",
        "\u200f",
        "\u202a",
        "\u202b",
        "\u202c",
        "\u202d",
        "\u202e",
        "\u2066",
        "\u2067",
        "\u2068",
        "\u2069",
        "\ufeff",
    }
)
_WHITESPACE_COLLAPSE = re.compile(r"\s+")
_MULTI_DOT_COLLAPSE = re.compile(r"\.{2,}")
_MAX_FILENAME_LEN = 180


def sanitize_filename(raw_name: str, *, max_len: int = _MAX_FILENAME_LEN) -> str:
    """Strip path traversal, null/control/bidi-override chars, and bound display filename."""
    normalized = raw_name.replace("\\", "/")
    basename = normalized.rsplit("/", maxsplit=1)[-1]
    cleaned_chars: list[str] = []
    for ch in basename:
        if ch in _BIDI_AND_CONTROL_CHARS:
            continue
        cat = unicodedata.category(ch)
        if cat.startswith("C"):
            continue
        cleaned_chars.append(ch)
    cleaned = _WHITESPACE_COLLAPSE.sub(" ", "".join(cleaned_chars)).strip(" .")
    cleaned = _MULTI_DOT_COLLAPSE.sub(".", cleaned)
    if not cleaned:
        return "unnamed"
    return cleaned[:max_len]


def sanitize_display_name(raw_value: str, *, max_len: int = 120) -> str:
    """Sanitize folder, tag, or document title without path splitting."""
    cleaned_chars: list[str] = []
    for ch in raw_value:
        if ch in _BIDI_AND_CONTROL_CHARS:
            continue
        if unicodedata.category(ch).startswith("C"):
            continue
        cleaned_chars.append(ch)
    return _WHITESPACE_COLLAPSE.sub(" ", "".join(cleaned_chars)).strip()[:max_len]
