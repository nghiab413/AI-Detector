"""Integration tests verifying Nginx TLS, redirects, security headers, and port isolation.

Run against the live Docker Compose stack by setting EDGE_BASE_URL=https://localhost
(or inside the stack against https://nginx:8443 via EDGE_BASE_URL).
"""

import os
import socket

import httpx
import pytest

EDGE_HTTPS_URL = os.getenv("EDGE_HTTPS_URL")
EDGE_HTTP_URL = os.getenv("EDGE_HTTP_URL")
CHECK_HOST_PORT_ISOLATION = os.getenv("CHECK_HOST_PORT_ISOLATION", "0") == "1"


@pytest.mark.skipif(not EDGE_HTTPS_URL, reason="Set EDGE_HTTPS_URL to run live edge tests")
@pytest.mark.asyncio
async def test_https_health_and_security_headers() -> None:
    """HTTPS health endpoint returns 200 and includes mandatory security headers."""
    assert EDGE_HTTPS_URL is not None
    # verify=False is used ONLY for local self-signed dev cert verification in tests.
    async with httpx.AsyncClient(verify=False, follow_redirects=False) as client:  # noqa: S501
        response = await client.get(f"{EDGE_HTTPS_URL}/api/v1/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"

    headers = {k.lower(): v for k, v in response.headers.items()}
    assert "max-age=" in headers.get("strict-transport-security", "")
    assert "frame-ancestors 'none'" in headers.get("content-security-policy", "")
    assert headers.get("x-content-type-options") == "nosniff"
    assert headers.get("x-frame-options") == "DENY"
    assert headers.get("referrer-policy") == "strict-origin-when-cross-origin"
    assert "nginx/" not in headers.get("server", "").lower()


@pytest.mark.skipif(not EDGE_HTTP_URL, reason="Set EDGE_HTTP_URL to run live redirect test")
@pytest.mark.asyncio
async def test_http_redirects_permanently_to_https() -> None:
    """Port 80 redirects all HTTP traffic to HTTPS with 301."""
    assert EDGE_HTTP_URL is not None
    async with httpx.AsyncClient(follow_redirects=False) as client:
        response = await client.get(f"{EDGE_HTTP_URL}/api/v1/health")

    assert response.status_code == 301
    assert response.headers.get("location", "").startswith("https://")


@pytest.mark.skipif(not EDGE_HTTPS_URL, reason="Set EDGE_HTTPS_URL to run live edge tests")
@pytest.mark.asyncio
async def test_frontend_root_and_forbidden_paths() -> None:
    """Root returns minimal frontend HTML; disallowed paths return 404."""
    assert EDGE_HTTPS_URL is not None
    async with httpx.AsyncClient(verify=False, follow_redirects=False) as client:  # noqa: S501
        root_resp = await client.get(f"{EDGE_HTTPS_URL}/")
        assert root_resp.status_code == 200
        assert "AIDetector" in root_resp.text

        for blocked in ("/admin", "/storage/", "/internal-probe", "/.env"):
            blocked_resp = await client.get(f"{EDGE_HTTPS_URL}{blocked}")
            assert blocked_resp.status_code == 404


@pytest.mark.skipif(
    not CHECK_HOST_PORT_ISOLATION,
    reason="Set CHECK_HOST_PORT_ISOLATION=1 when running from host to verify port isolation",
)
@pytest.mark.parametrize("port", [5432, 6379, 8000, 9000, 9001])
def test_internal_service_ports_not_exposed_on_host(port: int) -> None:
    """Internal services (postgres, redis, backend, rustfs) must not be reachable on host."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        result = sock.connect_ex(("127.0.0.1", port))
    assert result != 0, f"Internal port {port} should NOT be exposed on host!"
