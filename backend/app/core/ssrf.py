"""Multi-layer SSRF defense (resolve-and-pin) & HMAC-SHA256 webhook signature utilities."""

import hashlib
import hmac
import ipaddress
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

_CGNAT_NET = ipaddress.IPv4Network("100.64.0.0/10")
_METADATA_NET = ipaddress.IPv4Network("169.254.0.0/16")
_ZERO_NET = ipaddress.IPv4Network("0.0.0.0/8")
_ULA_V6_NET = ipaddress.IPv6Network("fc00::/7")
_LINK_LOCAL_V6_NET = ipaddress.IPv6Network("fe80::/10")

_FORBIDDEN_HOST_SUFFIXES: tuple[str, ...] = (
    ".localhost",
    ".local",
    ".internal",
    ".localdomain",
)
_FORBIDDEN_EXACT_HOSTS: frozenset[str] = frozenset(
    {
        "localhost",
        "metadata.google.internal",
        "metadata",
        "instance-data",
    }
)

IpAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
DnsResolver = Callable[[str, int], list[str]]


class SsrfBlockedError(ValueError):
    """Raised whenever a webhook URL or resolved target violates SSRF security rules."""

    def __init__(self, reason_code: str, message: str) -> None:
        super().__init__(message)
        self.reason_code = reason_code
        self.message = message


@dataclass(frozen=True, slots=True)
class ValidatedWebhookTarget:
    """Validated HTTPS webhook endpoint with DNS-resolved pinned public IP."""

    original_url: str
    hostname: str
    pinned_ip: str
    port: int
    path_and_query: str

    @property
    def pinned_request_url(self) -> str:
        """Build an HTTPS URL targeting the pinned IP directly (SNI & Host set separately)."""
        ip_obj = ipaddress.ip_address(self.pinned_ip)
        host_literal = f"[{self.pinned_ip}]" if ip_obj.version == 6 else self.pinned_ip
        return f"https://{host_literal}:{self.port}{self.path_and_query}"


def is_blocked_ip(raw_ip: str | IpAddress) -> bool:
    """Return True if an IPv4/IPv6 address (including mapped/tunnelled forms) is non-public."""
    addr: IpAddress = ipaddress.ip_address(raw_ip) if isinstance(raw_ip, str) else raw_ip

    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            return is_blocked_ip(addr.ipv4_mapped)
        if addr.sixtofour is not None and is_blocked_ip(addr.sixtofour):
            return True
        if addr.teredo is not None:
            server_ip, client_ip = addr.teredo
            if is_blocked_ip(server_ip) or is_blocked_ip(client_ip):
                return True
        if addr in _ULA_V6_NET or addr in _LINK_LOCAL_V6_NET:
            return True
        return (
            addr.is_private
            or addr.is_loopback
            or addr.is_link_local
            or addr.is_multicast
            or addr.is_reserved
            or addr.is_unspecified
            or not addr.is_global
        )

    if addr in _CGNAT_NET or addr in _METADATA_NET or addr in _ZERO_NET:
        return True
    return (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
        or not addr.is_global
    )


def default_dns_resolver(hostname: str, port: int) -> list[str]:
    """Resolve both A and AAAA records for `hostname` via OS getaddrinfo."""
    infos = socket.getaddrinfo(hostname, port, family=socket.AF_UNSPEC, type=socket.SOCK_STREAM)
    ips: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr:
            ip_str = str(sockaddr[0])
            if ip_str not in ips:
                ips.append(ip_str)
    return ips


def validate_webhook_url(
    raw_url: str,
    *,
    resolver: DnsResolver | None = None,
) -> ValidatedWebhookTarget:
    """Strictly validate an HTTPS:443 webhook URL and resolve-and-pin a public IP address."""
    cleaned = raw_url.strip()
    if not cleaned or len(cleaned) > 2048 or any(ord(ch) < 32 or ch.isspace() for ch in cleaned):
        raise SsrfBlockedError("URL_INVALID", "URL webhook không hợp lệ.")

    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() != "https":
        raise SsrfBlockedError("SCHEME_NOT_HTTPS", "Webhook chỉ chấp nhận giao thức HTTPS.")
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise SsrfBlockedError(
            "CREDENTIALS_FORBIDDEN", "Không được phép chứa thông tin xác thực trong URL webhook."
        )
    if parsed.fragment:
        raise SsrfBlockedError("URL_INVALID", "URL webhook không được chứa fragment (#).")

    try:
        port = parsed.port
    except ValueError as exc:
        raise SsrfBlockedError("PORT_NOT_ALLOWED", "Cổng URL webhook không hợp lệ.") from exc
    if port is not None and port != 443:
        raise SsrfBlockedError("PORT_NOT_ALLOWED", "Webhook chỉ cho phép cổng 443.")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname or hostname in _FORBIDDEN_EXACT_HOSTS:
        raise SsrfBlockedError("HOSTNAME_BLOCKED", "Tên miền webhook thuộc dải bị cấm.")
    if any(hostname.endswith(sfx) for sfx in _FORBIDDEN_HOST_SUFFIXES):
        raise SsrfBlockedError("HOSTNAME_BLOCKED", "Tên miền nội bộ không được phép làm webhook.")

    # Direct IP literal check
    resolved_ips: list[str]
    try:
        ip_literal = ipaddress.ip_address(hostname)
    except ValueError:
        resolve_fn = resolver or default_dns_resolver
        try:
            resolved_ips = resolve_fn(hostname, 443)
        except OSError as exc:
            raise SsrfBlockedError(
                "DNS_RESOLUTION_FAILED", "Không thể phân giải DNS cho tên miền webhook."
            ) from exc
        if not resolved_ips:
            raise SsrfBlockedError(
                "DNS_RESOLUTION_FAILED", "Tên miền webhook không trả về địa chỉ IP hợp lệ."
            ) from None
    else:
        resolved_ips = [str(ip_literal)]

    # Reject if ANY resolved A/AAAA record maps to a private/internal/metadata range
    for ip_str in resolved_ips:
        try:
            blocked = is_blocked_ip(ip_str)
        except ValueError as exc:
            raise SsrfBlockedError("IP_BLOCKED", "Địa chỉ IP phân giải không hợp lệ.") from exc
        if blocked:
            raise SsrfBlockedError(
                "IP_BLOCKED",
                "URL webhook trỏ tới dải IP nội bộ/loopback/metadata bị chặn (SSRF).",
            )

    path = parsed.path or "/"
    path_and_query = f"{path}?{parsed.query}" if parsed.query else path
    return ValidatedWebhookTarget(
        original_url=cleaned,
        hostname=hostname,
        pinned_ip=resolved_ips[0],
        port=443,
        path_and_query=path_and_query,
    )


def sign_webhook_payload(secret: str, timestamp: int, raw_body: bytes) -> str:
    """Compute `t=<ts>,v1=<hex_hmac_sha256>` signature header for outbound webhooks."""
    signed_content = f"{timestamp}.".encode("ascii") + raw_body
    digest = hmac.new(secret.encode("utf-8"), signed_content, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


def verify_webhook_signature(
    secret: str,
    signature_header: str,
    raw_body: bytes,
    *,
    now: int | None = None,
    tolerance_seconds: int = 300,
) -> bool:
    """Verify `X-AIDetector-Signature` header in constant time with replay window check."""
    parts: dict[str, str] = {}
    for item in signature_header.split(","):
        key, sep, val = item.strip().partition("=")
        if sep and key in ("t", "v1"):
            parts[key] = val.strip()
    if "t" not in parts or "v1" not in parts:
        return False
    try:
        ts = int(parts["t"])
    except ValueError:
        return False
    current = int(time.time()) if now is None else now
    if abs(current - ts) > tolerance_seconds:
        return False
    expected = sign_webhook_payload(secret, ts, raw_body)
    return hmac.compare_digest(expected, f"t={ts},v1={parts['v1']}")
