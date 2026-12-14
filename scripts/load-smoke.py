"""Light concurrent load smoke & 1,000-document similarity benchmark (AIDetector v2).

Exercises:
1. 20 concurrent `/api/v1/health` checks over HTTPS Nginx
2. 3 concurrent authenticated user flows (register, login, multi-file presign,
   realtime SSE `/api/v1/events/stream` handshake, dashboard read, clean account delete)
3. Similarity engine benchmark across 1,000 Vietnamese documents (winnowing + inverted
   index candidate retrieval + exact span alignment), asserting < 3.0s (`NFR-03`).

Run inside backend container:
    docker compose exec -T backend python - < scripts/load-smoke.py
"""

from __future__ import annotations

import asyncio
import statistics
import time
import uuid
from collections import defaultdict

import httpx

from app.similarity.alignment import align_candidate_tokens, compute_union_similarity_score
from app.similarity.tokenizer import tokenize_vietnamese_document
from app.similarity.winnowing import build_winnowing_fingerprints

BASE_URL = "https://nginx:8443"
PASSWORD = "LoadSmoke-StrongPass!2026"  # gitleaks:allow
ORIGIN_HEADERS = {"Origin": "https://localhost", "Sec-Fetch-Site": "same-origin"}


async def _measure_health(client: httpx.AsyncClient, n: int = 20) -> list[float]:
    async def _one() -> float:
        t0 = time.perf_counter()
        resp = await client.get("/api/v1/health")
        assert resp.status_code == 200, f"Health failed: {resp.status_code}"
        return (time.perf_counter() - t0) * 1000.0

    return list(await asyncio.gather(*(_one() for _ in range(n))))


_SEED_EMAILS = (
    "author@aidetector.dev",
    "member@aidetector.dev",
    "reviewer@aidetector.dev",
)
_SEED_PASSWORD = "DevSeed-Password!2026"  # gitleaks:allow


async def _run_user_flow(client: httpx.AsyncClient, idx: int) -> tuple[float, float, float, float]:
    email = f"load-smoke-{idx}-{uuid.uuid4().hex[:6]}@example.com"
    pw = PASSWORD
    created_temp = False
    reg = await client.post("/api/v1/auth/register", json={"email": email, "password": pw})
    if reg.status_code == 202:
        created_temp = True
    elif reg.status_code == 429:
        # Hourly register IP cap active: exercise concurrent flows using seeded dev accounts
        email = _SEED_EMAILS[idx % len(_SEED_EMAILS)]
        pw = _SEED_PASSWORD
    else:
        raise AssertionError(f"register failed: {reg.status_code} {reg.text}")

    t1 = time.perf_counter()
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert login.status_code == 200, f"login failed: {login.status_code} {login.text}"
    login_ms = (time.perf_counter() - t1) * 1000.0
    token = str(login.json()["access_token"])
    hdr = {"Authorization": f"Bearer {token}", **ORIGIN_HEADERS}

    # Multi-file presign upload (3 files concurrently per user)
    t2 = time.perf_counter()
    presigns = await asyncio.gather(
        *(
            client.post(
                "/api/v1/files/presign-upload",
                headers=hdr,
                json={"filename": f"load-{idx}-{j}.png", "content_type": "image/png", "size_bytes": 512},
            )
            for j in range(3)
        )
    )
    for p in presigns:
        assert p.status_code == 201, f"presign failed: {p.status_code} {p.text}"
    presign_ms = (time.perf_counter() - t2) * 1000.0

    # Realtime SSE stream handshake check (connect, verify 200 text/event-stream, disconnect cleanly)
    t_sse = time.perf_counter()
    async with client.stream("GET", "/api/v1/events/stream", headers=hdr) as sse_resp:
        assert sse_resp.status_code == 200, f"SSE failed: {sse_resp.status_code}"
        assert "text/event-stream" in sse_resp.headers.get("content-type", "")
    sse_ms = (time.perf_counter() - t_sse) * 1000.0

    # List analyses (dashboard read)
    t3 = time.perf_counter()
    listing = await client.get("/api/v1/analyses", headers=hdr)
    assert listing.status_code == 200
    list_ms = (time.perf_counter() - t3) * 1000.0

    # Clean up temporary user completely
    if created_temp:
        deleted = await client.request(
            "DELETE", "/api/v1/account", headers=hdr, json={"password": pw}
        )
        assert deleted.status_code == 204, f"cleanup failed: {deleted.status_code}"
    return login_ms, presign_ms, sse_ms, list_ms


def _benchmark_similarity_1000_docs() -> None:
    """Benchmark winnowing + inverted-index retrieval + alignment on 1,000 Vietnamese docs."""
    base_paragraph = (
        "Nghiên cứu này đánh giá hiệu quả của kiến trúc bốn tầng trong hệ thống thu nộp "
        "và kiểm duyệt học thuật trực tuyến, đảm bảo tính minh bạch, tách biệt trục ước lượng AI "
        "và đối chiếu tương đồng văn bản tiếng Việt trên tập dữ liệu thực nghiệm."
    )

    corpus_tokens = []
    inverted_index: dict[int, list[int]] = defaultdict(list)

    t_index_start = time.perf_counter()
    for i in range(1000):
        # 997 distinct docs + 3 docs sharing overlap with query
        if i in {123, 567, 890}:
            doc_text = (
                f"Báo cáo mẫu số {i}. {base_paragraph} "
                f"Phân tích bổ sung cho nhóm thử nghiệm thứ {i} với dữ liệu đo lường riêng."
            )
        else:
            doc_text = (
                f"Tài liệu học thuật độc lập mã {i} trình bày phương pháp khảo sát số {i * 7} "
                f"về chủ đề mạng máy tính, cơ sở dữ liệu phân tán và tối ưu truy vấn bậc {i % 19} "
                f"trong môi trường giáo dục đại học năm {2020 + (i % 7)}."
            )
        tok = tokenize_vietnamese_document(doc_text)
        fps = build_winnowing_fingerprints(tok)
        corpus_tokens.append(tok)
        for fp in fps:
            inverted_index[fp.hash_value].append(i)
    index_ms = (time.perf_counter() - t_index_start) * 1000.0

    query_text = (
        f"Tiểu luận tổng hợp cuối kỳ. {base_paragraph} "
        "Kết luận nhấn mạnh vai trò đánh giá của giảng viên kiểm duyệt."
    )
    t_query_start = time.perf_counter()
    q_tok = tokenize_vietnamese_document(query_text)
    q_fps = build_winnowing_fingerprints(q_tok)

    candidate_hits: dict[int, int] = defaultdict(int)
    for fp in q_fps:
        for doc_idx in inverted_index.get(fp.hash_value, ()):
            candidate_hits[doc_idx] += 1

    top_candidates = sorted(candidate_hits.items(), key=lambda kv: kv[1], reverse=True)[:10]
    covered_sets: list[set[int]] = []
    for doc_idx, _hits in top_candidates:
        cand_tok = corpus_tokens[doc_idx]
        match = align_candidate_tokens(q_tok, cand_tok)
        if match is not None:
            covered_sets.append(match.covered_token_indices)

    score, _matched_count = compute_union_similarity_score(covered_sets, q_tok.countable_count)
    query_ms = (time.perf_counter() - t_query_start) * 1000.0

    assert len(top_candidates) >= 3, f"Expected >=3 matched candidates, got {len(top_candidates)}"
    assert score > 30.0, f"Expected union similarity score > 30%, got {score}"
    assert query_ms < 3000.0, f"NFR-03 violation: 1000-doc similarity took {query_ms:.1f}ms (>= 3000ms)"
    print(
        f"[BENCH] Similarity 1,000 docs: index={index_ms:.1f}ms, "
        f"query+align={query_ms:.1f}ms (< 3000ms NFR-03), "
        f"matches={len(top_candidates)}, union_score={score:.1f}%"
    )


async def main() -> None:
    # verify=False ONLY for self-signed dev cert on internal nginx:8443 smoke check
    async with httpx.AsyncClient(
        base_url=BASE_URL,
        verify=False,  # noqa: S501
        headers=ORIGIN_HEADERS,
        timeout=30.0,
    ) as client:
        health_lat = await _measure_health(client, n=20)
        p95_health = sorted(health_lat)[int(len(health_lat) * 0.95) - 1]
        print(
            f"[LOAD] 20 concurrent /health: median={statistics.median(health_lat):.1f}ms "
            f"p95={p95_health:.1f}ms (0 errors)"
        )

        # 3 concurrent end-to-end user flows (auth + 3x presign + SSE + dashboard + delete)
        results = await asyncio.gather(*(_run_user_flow(client, i) for i in range(3)))
        login_lat = [r[0] for r in results]
        presign_lat = [r[1] for r in results]
        sse_lat = [r[2] for r in results]
        list_lat = [r[3] for r in results]
        print(
            f"[LOAD] 3 concurrent v2 flows (login + 3x presign + SSE + list): "
            f"login_avg={statistics.mean(login_lat):.1f}ms "
            f"presign3_avg={statistics.mean(presign_lat):.1f}ms "
            f"sse_avg={statistics.mean(sse_lat):.1f}ms "
            f"list_avg={statistics.mean(list_lat):.1f}ms (0 5xx, all temp accounts deleted)"
        )

    _benchmark_similarity_1000_docs()


if __name__ == "__main__":
    asyncio.run(main())
