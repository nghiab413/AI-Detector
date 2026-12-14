"""Deterministic 5-word k-shingle + Winnowing (w=4) fingerprinting (docs/specs/13)."""

import hashlib
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass

from app.similarity.tokenizer import TokenizedDocument

SHINGLE_K = 5
WINNOW_W = 4
MAX_FINGERPRINTS = 50_000


@dataclass(frozen=True, slots=True)
class Fingerprint:
    """Selected winnowing fingerprint with token offset and character span."""

    hash_value: int
    token_offset: int
    char_start: int
    char_end: int


def shingle_hash(words: Sequence[str]) -> int:
    """Compute signed 64-bit deterministic BLAKE2b hash for a sequence of k normalized words."""
    joined = "\x1f".join(words).encode("utf-8")
    digest = hashlib.blake2b(joined, digest_size=8).digest()
    return int.from_bytes(digest, byteorder="big", signed=True)


def compute_shingle_hashes(words: Sequence[str], *, k: int = SHINGLE_K) -> list[int]:
    """Batch-hash all k-shingles over `words` with single-pass UTF-8 pre-encoding."""
    n = len(words)
    if n < k:
        return []
    encoded = [w.encode("utf-8") for w in words]
    blake2b = hashlib.blake2b
    from_bytes = int.from_bytes
    sep = b"\x1f"
    join = sep.join
    return [
        from_bytes(
            blake2b(join(encoded[offset : offset + k]), digest_size=8).digest(), "big", signed=True
        )
        for offset in range(n - k + 1)
    ]


def build_winnowing_fingerprints(
    tokenized: TokenizedDocument,
    *,
    k: int = SHINGLE_K,
    w: int = WINNOW_W,
    max_fingerprints: int = MAX_FINGERPRINTS,
) -> list[Fingerprint]:
    """Generate O(N) monotonic-deque winnowing text fingerprints over countable NFC tokens."""
    tokens = tokenized.countable_tokens
    n = len(tokens)
    if n < k:
        return []

    hashes = compute_shingle_hashes([t.text for t in tokens], k=k)
    m = len(hashes)
    if m <= w:
        best_pos = min(range(m), key=lambda idx: (hashes[idx], -idx))
        fingerprints = [
            Fingerprint(
                hash_value=hashes[best_pos],
                token_offset=best_pos,
                char_start=tokens[best_pos].char_start,
                char_end=tokens[best_pos + k - 1].char_end,
            )
        ]
    else:
        fingerprints = []
        dq: deque[int] = deque()
        last_selected_pos = -1
        for pos, hv in enumerate(hashes):
            while dq and hashes[dq[-1]] >= hv:
                dq.pop()
            dq.append(pos)
            if dq[0] <= pos - w:
                dq.popleft()
            if pos >= w - 1:
                best_pos = dq[0]
                if best_pos != last_selected_pos:
                    fingerprints.append(
                        Fingerprint(
                            hash_value=hashes[best_pos],
                            token_offset=best_pos,
                            char_start=tokens[best_pos].char_start,
                            char_end=tokens[best_pos + k - 1].char_end,
                        )
                    )
                    last_selected_pos = best_pos

    if len(fingerprints) > max_fingerprints:
        step = max(2, (len(fingerprints) + max_fingerprints - 1) // max_fingerprints)
        fingerprints = fingerprints[::step][:max_fingerprints]
    return fingerprints
