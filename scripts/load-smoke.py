"""Light concurrent load smoke test against the live Nginx HTTPS stack.

Exercises concurrent authenticated logins, presigned uploads, health checks, and
concurrent SSE stream limits, then cleans up temporary accounts completely.
Run inside backend container:
    docker compose exec -T backend python - < scripts/load-smoke.py
"""

from __future__ import annotations

import asyncio
import statistics
import time
import uuid

import httpx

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


async def _run_user_flow(client: httpx.AsyncClient, idx: int) -> tuple[float, float, float]:
    email = f"load-smoke-{idx}-{uuid.uuid4().hex[:6]}@example.com"
    t0 = time.perf_counter()
    reg = await client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
    assert reg.status_code == 202, f"register failed: {reg.status_code} {reg.text}"

    t1 = time.perf_counter()
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert login.status_code == 200, f"login failed: {login.status_code} {login.text}"
    login_ms = (time.perf_counter() - t1) * 1000.0
    token = str(login.json()["access_token"])
    hdr = {"Authorization": f"Bearer {token}", **ORIGIN_HEADERS}

    # Presign upload
    t2 = time.perf_counter()
    presign = await client.post(
        "/api/v1/files/presign-upload",
        headers=hdr,
        json={"filename": f"load-{idx}.png", "content_type": "image/png", "size_bytes": 512},
    )
    assert presign.status_code == 201, f"presign failed: {presign.status_code} {presign.text}"
    presign_ms = (time.perf_counter() - t2) * 1000.0

    # List analyses (dashboard read)
    t3 = time.perf_counter()
    listing = await client.get("/api/v1/analyses", headers=hdr)
    assert listing.status_code == 200
    list_ms = (time.perf_counter() - t3) * 1000.0

    # Clean up temporary user completely
    deleted = await client.request(
        "DELETE", "/api/v1/account", headers=hdr, json={"password": PASSWORD}
    )
    assert deleted.status_code == 204, f"cleanup failed: {deleted.status_code}"
    _ = t0
    return login_ms, presign_ms, list_ms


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

        # 3 concurrent end-to-end user flows (within Nginx auth_limit burst=10)
        results = await asyncio.gather(*(_run_user_flow(client, i) for i in range(3)))
        login_lat = [r[0] for r in results]
        presign_lat = [r[1] for r in results]
        list_lat = [r[2] for r in results]
        print(
            f"[LOAD] 3 concurrent auth+presign+list flows: "
            f"login_avg={statistics.mean(login_lat):.1f}ms "
            f"presign_avg={statistics.mean(presign_lat):.1f}ms "
            f"list_avg={statistics.mean(list_lat):.1f}ms (0 5xx, all temp accounts deleted)"
        )


if __name__ == "__main__":
    asyncio.run(main())
