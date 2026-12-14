"""Unit tests for Phase 12 SSRF defense, HMAC signing, formula sanitization, and PDF+QR."""

from __future__ import annotations

import io
import time
from datetime import UTC, datetime

import openpyxl
import pytest

from app.core.pdf_report import (
    PdfReportPayload,
    generate_verification_pdf,
    sanitize_pdf_text,
    sign_pdf_verification,
    verify_pdf_hmac,
)
from app.core.spreadsheet import (
    build_csv_bytes,
    build_xlsx_bytes,
    sanitize_spreadsheet_cell,
)
from app.core.ssrf import (
    SsrfBlockedError,
    is_blocked_ip,
    sign_webhook_payload,
    validate_webhook_url,
    verify_webhook_signature,
)

# ── SSRF Defense Matrix ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "ip_str",
    [
        "127.0.0.1",
        "127.255.255.254",
        "10.0.0.1",
        "172.16.0.1",
        "172.31.255.254",
        "192.168.1.10",
        "169.254.169.254",  # AWS/GCP/Azure metadata
        "100.64.0.1",  # CGNAT
        "0.0.0.0",  # noqa: S104
        "224.0.0.1",  # multicast
        "255.255.255.255",
        "::1",
        "::",
        "fc00::1",
        "fd12:3456::1",
        "fe80::1",
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
        "::ffff:10.0.0.5",
        "2002:7f00:0001::1",  # 6to4 mapped 127.0.0.1
        "2001:0000:4136:e378:8000:63bf:3fff:fdd2",  # Teredo
    ],
)
def test_ssrf_blocks_all_non_public_ips(ip_str: str) -> None:
    assert is_blocked_ip(ip_str) is True


def test_ssrf_edge_cases_and_dns_errors() -> None:
    # Missing URL / oversized URL / bad port / DNS OSError / empty DNS / invalid IP from resolver
    with pytest.raises(SsrfBlockedError) as e_long:
        validate_webhook_url("https://hooks.example.com/" + "a" * 2050)
    assert e_long.value.reason_code == "URL_INVALID"

    with pytest.raises(SsrfBlockedError) as e_port:
        validate_webhook_url("https://hooks.example.com:abc/cb")
    assert e_port.value.reason_code == "PORT_NOT_ALLOWED"

    def _os_err_resolver(_h: str, _p: int) -> list[str]:
        raise OSError("NXDOMAIN")

    with pytest.raises(SsrfBlockedError) as e_dns:
        validate_webhook_url("https://hooks.example.com/cb", resolver=_os_err_resolver)
    assert e_dns.value.reason_code == "DNS_RESOLUTION_FAILED"

    with pytest.raises(SsrfBlockedError) as e_empty:
        validate_webhook_url("https://hooks.example.com/cb", resolver=lambda _h, _p: [])
    assert e_empty.value.reason_code == "DNS_RESOLUTION_FAILED"

    with pytest.raises(SsrfBlockedError) as e_bad_ip:
        validate_webhook_url("https://hooks.example.com/cb", resolver=lambda _h, _p: ["not-an-ip"])
    assert e_bad_ip.value.reason_code == "IP_BLOCKED"

    # Non-integer timestamp in webhook signature header
    assert not verify_webhook_signature("whsec_x", "t=notanint,v1=deadbeef", b"{}")


def test_ssrf_default_dns_resolver(monkeypatch: pytest.MonkeyPatch) -> None:
    import socket

    from app.core.ssrf import default_dns_resolver

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, family=0, type=0: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
        ],
    )
    ips = default_dns_resolver("hooks.example.com", 443)
    assert ips == ["93.184.216.34"]


@pytest.mark.parametrize(
    "ip_str",
    ["93.184.216.34", "1.1.1.1", "2606:2800:220:1:248:1893:25c8:1946"],
)
def test_ssrf_allows_global_public_ips(ip_str: str) -> None:
    assert is_blocked_ip(ip_str) is False


@pytest.mark.parametrize(
    "url",
    [
        "http://hooks.example.com/events",
        "ftp://hooks.example.com/events",
        "https://hooks.example.com:8443/events",
        "https://user:pass@hooks.example.com/events",
        "https://localhost/events",
        "https://sub.localhost/events",
        "https://service.local/events",
        "https://db.internal/events",
        "https://127.0.0.1/events",
        "https://169.254.169.254/latest/meta-data/",
        "https://[::1]/events",
        "https://[::ffff:127.0.0.1]/events",
        "https://",
        "",
    ],
)
def test_ssrf_rejects_unsafe_webhook_urls(url: str) -> None:
    def _dummy_resolver(host: str, port: int) -> list[str]:
        _ = (host, port)
        return ["93.184.216.34"]

    with pytest.raises(SsrfBlockedError):
        validate_webhook_url(url, resolver=_dummy_resolver)


def test_ssrf_rejects_dns_rebinding_or_mixed_private_record() -> None:
    def _mixed_resolver(host: str, port: int) -> list[str]:
        _ = (host, port)
        return ["93.184.216.34", "10.0.0.8"]

    with pytest.raises(SsrfBlockedError) as exc_info:
        validate_webhook_url("https://hooks.example.com/cb", resolver=_mixed_resolver)
    assert exc_info.value.reason_code == "IP_BLOCKED"


def test_ssrf_accepts_and_pins_public_ipv4_and_ipv6() -> None:
    target_v4 = validate_webhook_url(
        "https://hooks.example.com/v1/events?a=1",
        resolver=lambda _h, _p: ["93.184.216.34"],
    )
    assert target_v4.hostname == "hooks.example.com"
    assert target_v4.pinned_ip == "93.184.216.34"
    assert target_v4.pinned_request_url == "https://93.184.216.34:443/v1/events?a=1"

    target_v6 = validate_webhook_url(
        "https://hooks.example.com/v1/events",
        resolver=lambda _h, _p: ["2606:2800:220:1:248:1893:25c8:1946"],
    )
    assert target_v6.pinned_request_url == (
        "https://[2606:2800:220:1:248:1893:25c8:1946]:443/v1/events"
    )


# ── Webhook HMAC-SHA256 Signing & Replay Protection ──────────────────────────


def test_webhook_hmac_signature_and_replay_window() -> None:
    secret = "unit-hmac-key-demo"
    payload = b'{"event":"analysis.completed","id":"evt_1"}'
    now_ts = int(time.time())
    header = sign_webhook_payload(secret, now_ts, payload)

    assert verify_webhook_signature(secret, header, payload, now=now_ts + 10)
    # Tampered payload fails
    assert not verify_webhook_signature(secret, header, payload + b" ", now=now_ts + 10)
    # Expired replay window fails
    assert not verify_webhook_signature(
        secret,
        header,
        payload,
        tolerance_seconds=300,
        now=now_ts + 400,
    )
    # Malformed header fails
    assert not verify_webhook_signature(secret, "invalid", payload, now=now_ts)


# ── Spreadsheet Formula Injection Neutralization ─────────────────────────────


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("=CMD|' /C calc'!A0", "'=CMD|' /C calc'!A0"),
        ("+SUM(A1:A2)", "'+SUM(A1:A2)"),
        ("-1+1", "'-1+1"),
        ("@SUM(1,2)", "'@SUM(1,2)"),
        ("\t=1+1", "'\t=1+1"),
        ("\r=1+1", "'\r=1+1"),
        ('   =HYPERLINK("http://evil")', '\'   =HYPERLINK("http://evil")'),
        ("Normal Vietnamese title: Báo cáo AI", "Normal Vietnamese title: Báo cáo AI"),
        (None, ""),
        (42.5, "42.5"),
    ],
)
def test_spreadsheet_formula_injection_neutralized(raw: object, expected: str) -> None:
    assert sanitize_spreadsheet_cell(raw) == expected


def test_csv_utf8_bom_and_xlsx_generation() -> None:
    headers = ["Title", "Score"]
    rows = [['=HYPERLINK("http://evil")', 82.5], ["Báo cáo kiểm tra tiếng Việt", 12.0]]

    csv_bytes = build_csv_bytes(headers, rows)
    assert csv_bytes.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM
    decoded = csv_bytes.decode("utf-8-sig")
    assert "'=HYPERLINK" in decoded
    assert "Báo cáo kiểm tra tiếng Việt" in decoded

    xlsx_bytes = build_xlsx_bytes("Submissions", headers, rows)
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), read_only=True)
    ws = wb["Submissions"]
    sheet_rows = list(ws.iter_rows(values_only=True))
    assert sheet_rows[0] == ("Title", "Score")
    assert sheet_rows[1][0] == '\'=HYPERLINK("http://evil")'
    assert sheet_rows[2][0] == "Báo cáo kiểm tra tiếng Việt"
    wb.close()


# ── Adversarial PDF + QR + HMAC Verification ─────────────────────────────────


def test_adversarial_pdf_generation_and_hmac() -> None:
    long_unbroken = "A" * 5000
    adversarial_title = f"<script>alert(1)</script> \u202eBáo cáo tiếng Việt {long_unbroken[:200]}"
    sanitized = sanitize_pdf_text(adversarial_title, max_len=300)
    assert "<script>" not in sanitized
    assert "\u202e" not in sanitized

    exported_at = datetime(2026, 12, 11, 10, 0, 0, tzinfo=UTC)
    payload = PdfReportPayload(
        export_id="exp-1234",
        verify_code="vrf_testcode123",
        verify_url="https://localhost/verify/vrf_testcode123",
        locale="vi",
        exported_at=exported_at,
        workspace_name="Khoa Công nghệ Thông tin & AI",
        campaign_title="Đợt nộp Luận văn 2026",
        document_ref="DOC-12345678",
        document_title=adversarial_title,
        author_display="Nguyễn Văn Ánh",
        anonymized=False,
        file_sha256="b" * 64,
        submission_status="flagged",
        ai_probability=78.4,
        ai_confidence=0.89,
        ai_explanation=f"Tóm tắt tiếng Việt có dấu {long_unbroken}",
        signals=(("llm_perplexity_uniformity", "high", "0.84"),),
        similarity_included=True,
        similarity_score=19.2,
        similarity_sources=(),
        reviews=(),
    )
    pdf_bytes, pdf_sha256 = generate_verification_pdf(payload)
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 1500
    assert len(pdf_sha256) == 64

    sig = sign_pdf_verification(
        secret="unit-test-hmac-secret",
        export_id=payload.export_id,
        pdf_sha256=pdf_sha256,
        exported_at_iso=exported_at.isoformat(),
    )
    assert verify_pdf_hmac(
        secret="unit-test-hmac-secret",
        export_id=payload.export_id,
        pdf_sha256=pdf_sha256,
        exported_at_iso=exported_at.isoformat(),
        expected_signature=sig,
    )
    assert not verify_pdf_hmac(
        secret="unit-test-hmac-secret",
        export_id=payload.export_id,
        pdf_sha256="0" * 64,
        exported_at_iso=exported_at.isoformat(),
        expected_signature=sig,
    )
