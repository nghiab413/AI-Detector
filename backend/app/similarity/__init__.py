"""Worker-only plagiarism / similarity matching package (text winnowing & image perceptual)."""

from app.similarity.alignment import (
    AlignedSpan,
    CandidateMatchResult,
    align_candidate_tokens,
    compute_union_similarity_score,
)
from app.similarity.image_similarity import (
    ImageHashPair,
    compare_image_hash_pairs,
    compute_image_perceptual_hashes,
    compute_perceptual_hashes_from_pil,
    extract_embedded_image_hashes_docx,
    extract_embedded_image_hashes_pdf,
    hamming_distance_hex,
)
from app.similarity.metadata_matcher import compute_metadata_overlap
from app.similarity.tokenizer import (
    MAX_TEXT_CHARS,
    Token,
    TokenizedDocument,
    normalize_document_text,
    tokenize_vietnamese_document,
)
from app.similarity.winnowing import (
    MAX_FINGERPRINTS,
    SHINGLE_K,
    WINNOW_W,
    Fingerprint,
    build_winnowing_fingerprints,
    shingle_hash,
)

__all__ = [
    "MAX_FINGERPRINTS",
    "MAX_TEXT_CHARS",
    "SHINGLE_K",
    "WINNOW_W",
    "AlignedSpan",
    "CandidateMatchResult",
    "Fingerprint",
    "ImageHashPair",
    "Token",
    "TokenizedDocument",
    "align_candidate_tokens",
    "build_winnowing_fingerprints",
    "compare_image_hash_pairs",
    "compute_image_perceptual_hashes",
    "compute_metadata_overlap",
    "compute_perceptual_hashes_from_pil",
    "compute_union_similarity_score",
    "extract_embedded_image_hashes_docx",
    "extract_embedded_image_hashes_pdf",
    "hamming_distance_hex",
    "normalize_document_text",
    "shingle_hash",
    "tokenize_vietnamese_document",
]
