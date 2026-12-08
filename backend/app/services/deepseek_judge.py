"""DeepSeek-Judge auxiliary signal with nonce prompt-injection defense & long-doc chunking."""

import asyncio
import re
from dataclasses import dataclass
from typing import Literal

import structlog
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.i18n import normalize_locale
from app.forensics.base import SignalResult, sanitize_text
from app.schemas.analysis import SuspiciousSpanOut
from app.services.deepseek import (
    ChatMessage,
    DeepSeekBudgetExceededError,
    DeepSeekClient,
    DeepSeekError,
)
from app.services.prompt_guard import build_judge_system_prompt, wrap_untrusted_content

logger = structlog.get_logger(__name__)

MAX_JUDGE_WEIGHT = 0.45
DEFAULT_JUDGE_WEIGHT = 0.40
MAX_WORDS_PER_CHUNK = 3_500
MAX_CHUNKS = 6
MAX_SUSPICIOUS_SPANS = 15

_WORD_BOUNDARY_RE = re.compile(r"\S+")


class JudgeSpan(BaseModel):
    """Single suspicious span returned inside DeepSeek-Judge JSON output."""

    model_config = ConfigDict(extra="forbid")

    start: int = Field(ge=0)
    end: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=500)
    severity: Literal["low", "medium", "high"] = "medium"

    @model_validator(mode="after")
    def validate_bounds(self) -> "JudgeSpan":
        if self.end < self.start:
            self.end = self.start
        self.reason = sanitize_text(self.reason, max_len=500)
        return self


class DeepSeekJudgeOutput(BaseModel):
    """Strict schema validated on every DeepSeek-Judge JSON response (`extra='forbid'`)."""

    model_config = ConfigDict(extra="forbid")

    ai_likelihood: float = Field(ge=0.0, le=1.0)
    rationale: str = Field(min_length=1, max_length=2000)
    suspicious_spans: list[JudgeSpan] = Field(default_factory=list, max_length=15)
    edit_signs: list[str] = Field(default_factory=list, max_length=15)

    @model_validator(mode="after")
    def sanitize_fields(self) -> "DeepSeekJudgeOutput":
        self.rationale = sanitize_text(self.rationale, max_len=1500)
        self.edit_signs = [sanitize_text(s, max_len=300) for s in self.edit_signs if s.strip()]
        return self


@dataclass(frozen=True, slots=True)
class TextChunk:
    """Slice of a long document tracking original character offsets."""

    start_char: int
    end_char: int
    text: str
    word_count: int


@dataclass(frozen=True, slots=True)
class DeepSeekJudgeResult:
    """Structured outcome from running DeepSeek-Judge across one or more text chunks."""

    signal: SignalResult
    suspicious_spans: list[SuspiciousSpanOut]
    edit_signs: list[str]
    total_tokens: int
    chunk_count: int


def chunk_document_text(
    text: str,
    *,
    max_words_per_chunk: int = MAX_WORDS_PER_CHUNK,
    max_chunks: int = MAX_CHUNKS,
) -> list[TextChunk]:
    """Split long text into up to `max_chunks` chunks (prioritizing start, middle, end)."""
    matches = list(_WORD_BOUNDARY_RE.finditer(text))
    total_words = len(matches)
    if total_words == 0:
        return []
    if total_words <= max_words_per_chunk:
        return [TextChunk(start_char=0, end_char=len(text), text=text, word_count=total_words)]

    all_chunks: list[TextChunk] = []
    for start_idx in range(0, total_words, max_words_per_chunk):
        end_idx = min(total_words, start_idx + max_words_per_chunk)
        char_start = matches[start_idx].start()
        char_end = matches[end_idx - 1].end()
        all_chunks.append(
            TextChunk(
                start_char=char_start,
                end_char=char_end,
                text=text[char_start:char_end],
                word_count=end_idx - start_idx,
            )
        )

    if len(all_chunks) <= max_chunks:
        return all_chunks

    # Prioritize start, evenly spaced middle chunks, and end
    picked_indices = [0]
    middle_slots = max_chunks - 2
    if middle_slots > 0:
        step = (len(all_chunks) - 2) / (middle_slots + 1)
        for slot in range(1, middle_slots + 1):
            idx = max(1, min(len(all_chunks) - 2, round(slot * step)))
            if idx not in picked_indices:
                picked_indices.append(idx)
    picked_indices.append(len(all_chunks) - 1)
    return [all_chunks[i] for i in sorted(set(picked_indices))[:max_chunks]]


async def _evaluate_chunk(
    chunk: TextChunk,
    *,
    client: DeepSeekClient,
    user_id: str | None,
    sem: asyncio.Semaphore,
    output_language: str = "vi",
) -> tuple[TextChunk, DeepSeekJudgeOutput, int]:
    lang = normalize_locale(output_language)
    wrapped = wrap_untrusted_content(chunk.text, max_chars=24_000, output_language=lang)
    messages = [
        ChatMessage(
            role="system",
            content=build_judge_system_prompt(wrapped.nonce, output_language=lang),
        ),
        ChatMessage(role="user", content=wrapped.wrapped_text),
    ]
    async with sem:
        res = await client.complete_json(
            messages=messages,
            response_model=DeepSeekJudgeOutput,
            user_id=user_id,
            temperature=0.1,
            max_tokens=1200,
        )
    return chunk, res.parsed, res.usage.total_tokens


async def evaluate_deepseek_judge(
    text: str,
    *,
    client: DeepSeekClient | None,
    user_id: str | None = None,
    weight: float = DEFAULT_JUDGE_WEIGHT,
    max_concurrency: int = 3,
    output_language: str = "vi",
) -> DeepSeekJudgeResult:
    """Run DeepSeek as ONE bounded-weight auxiliary judge signal with prompt-injection defense."""
    lang = normalize_locale(output_language)
    capped_weight = min(max(0.0, weight), MAX_JUDGE_WEIGHT)
    display_name = (
        "Auxiliary Writing-Style Evaluation (DeepSeek)"
        if lang == "en"
        else "Đánh giá phong cách văn bản bổ trợ (DeepSeek)"
    )
    signal_name = "txt_deepseek_judge"

    chunks = chunk_document_text(text)
    total_words = sum(c.word_count for c in chunks)
    if total_words < 30:
        short_evidence = (
            "Document text is too short (under 30 words) to run auxiliary style evaluation."
            if lang == "en"
            else "Văn bản quá ngắn (dưới 30 từ) nên không gọi đánh giá phong cách bổ trợ."
        )
        return DeepSeekJudgeResult(
            signal=SignalResult(
                signal_name=signal_name,
                display_name=display_name,
                target_axis="ai",
                value=None,
                weight=capped_weight,
                status="n/a",
                evidence=short_evidence,
                details={"word_count": total_words, "chunks": 0},
            ),
            suspicious_spans=[],
            edit_signs=[],
            total_tokens=0,
            chunk_count=0,
        )

    if client is None:
        na_evidence = (
            "DeepSeek auxiliary judge is disabled; score computed from local signals."
            if lang == "en"
            else "Chưa bật đánh giá bổ trợ DeepSeek; điểm được tính từ các tín hiệu cục bộ."
        )
        return DeepSeekJudgeResult(
            signal=SignalResult(
                signal_name=signal_name,
                display_name=display_name,
                target_axis="ai",
                value=None,
                weight=capped_weight,
                status="n/a",
                evidence=na_evidence,
                details={"word_count": total_words, "chunks": len(chunks)},
            ),
            suspicious_spans=[],
            edit_signs=[],
            total_tokens=0,
            chunk_count=0,
        )

    sem = asyncio.Semaphore(max(1, max_concurrency))
    try:
        results = await asyncio.gather(
            *[
                _evaluate_chunk(
                    ch,
                    client=client,
                    user_id=user_id,
                    sem=sem,
                    output_language=lang,
                )
                for ch in chunks
            ]
        )
    except DeepSeekBudgetExceededError:
        raise
    except DeepSeekError as exc:
        logger.warning("deepseek_judge_degraded", error_type=type(exc).__name__)
        degraded_evidence = (
            "Unable to retrieve auxiliary DeepSeek style evaluation; score was computed "
            "automatically from the remaining local signals."
            if lang == "en"
            else (
                "Không thể nhận đánh giá phong cách bổ trợ từ DeepSeek; "
                "hệ thống đã tự động tính điểm dựa trên các tín hiệu cục bộ còn lại."
            )
        )
        return DeepSeekJudgeResult(
            signal=SignalResult(
                signal_name=signal_name,
                display_name=display_name,
                target_axis="ai",
                value=None,
                weight=capped_weight,
                status="error",
                evidence=degraded_evidence,
                details={"error_type": type(exc).__name__, "chunks": len(chunks)},
            ),
            suspicious_spans=[],
            edit_signs=[],
            total_tokens=0,
            chunk_count=len(chunks),
        )

    weighted_num = 0.0
    weighted_den = 0
    total_tokens = 0
    merged_spans: list[SuspiciousSpanOut] = []
    merged_edits: list[str] = []
    rationales: list[str] = []

    for ch, parsed, tokens in results:
        weighted_num += parsed.ai_likelihood * ch.word_count
        weighted_den += ch.word_count
        total_tokens += tokens
        rationales.append(parsed.rationale)
        for sign in parsed.edit_signs:
            if sign not in merged_edits and len(merged_edits) < 12:
                merged_edits.append(sign)
        for sp in parsed.suspicious_spans:
            if len(merged_spans) >= MAX_SUSPICIOUS_SPANS:
                break
            global_start = min(len(text), ch.start_char + sp.start)
            global_end = min(len(text), max(global_start, ch.start_char + sp.end))
            snippet = (
                sanitize_text(text[global_start:global_end], max_len=400)
                if global_end > global_start
                else None
            )
            merged_spans.append(
                SuspiciousSpanOut(
                    start=global_start,
                    end=global_end,
                    quote=snippet or None,
                    score=round(parsed.ai_likelihood, 4),
                    reason=sp.reason,
                    severity=sp.severity,
                )
            )

    score = round(max(0.0, min(1.0, weighted_num / max(weighted_den, 1))), 4)
    summary_rationale = " ".join(rationales[:2])[:950]
    return DeepSeekJudgeResult(
        signal=SignalResult(
            signal_name=signal_name,
            display_name=display_name,
            target_axis="ai",
            value=score,
            weight=capped_weight,
            status="ok",
            evidence=summary_rationale,
            details={
                "chunks_analyzed": len(chunks),
                "total_tokens": total_tokens,
                "suspicious_span_count": len(merged_spans),
                "edit_signs_count": len(merged_edits),
            },
            limitations=[
                (
                    "LLM writing-style assessment serves only as an auxiliary signal "
                    "(weight capped at 45%) and may exhibit bias."
                    if lang == "en"
                    else (
                        "Đánh giá từ mô hình ngôn ngữ chỉ đóng vai trò tín hiệu phụ trợ "
                        "(trọng số giới hạn tối đa 45%) và có thể có thiên lệch."
                    )
                )
            ],
        ),
        suspicious_spans=merged_spans,
        edit_signs=merged_edits,
        total_tokens=total_tokens,
        chunk_count=len(chunks),
    )
