"""Unit tests for MailerService: Jinja2 XSS autoescape, CRLF header injection, & masked logs."""

from email.message import EmailMessage

import pytest
import structlog.testing

from app.services.mailer import (
    MailerService,
    mask_email,
    sanitize_header_value,
    validate_recipient_email,
)
from tests.conftest import make_test_settings


class _FakeTransport:
    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    async def send_message(self, message: EmailMessage) -> None:
        self.sent.append(message)


def test_email_masking_and_header_sanitization() -> None:
    """Masking hides local part; CRLF injection in email is rejected and stripped in subject."""
    assert mask_email("alice.smith@example.com") == "a***@example.com"
    assert mask_email("not-an-email") == "***"

    assert sanitize_header_value("Reset\r\nBcc: evil@attacker.com\nNow") == (
        "Reset Bcc: evil@attacker.com Now"
    )
    assert "\r" not in sanitize_header_value("Hello\r\nWorld")
    assert "\n" not in sanitize_header_value("Hello\r\nWorld")

    assert validate_recipient_email("  user@example.com ") == "user@example.com"
    for bad in (
        "victim@example.com\r\nBcc: evil@attacker.com",
        "victim@example.com\nCc: x@y.com",
        "bad\x00@example.com",
        "not-an-email",
    ):
        with pytest.raises(ValueError):
            validate_recipient_email(bad)


async def test_mailer_escapes_xss_neutralizes_js_links_and_masks_logs() -> None:
    """Malicious <script>, javascript: URLs, and CRLF subject are neutralized; logs mask PII."""
    settings = make_test_settings()
    transport = _FakeTransport()
    mailer = MailerService(settings, transport=transport)
    secret_token = "tok_super_secret_reset_9876543210"

    with structlog.testing.capture_logs() as logs:
        rendered = await mailer.send_templated_email(
            to_email="victim.user@example.com",
            subject="Xác nhận\r\nBcc: attacker@evil.com",
            template_name="notification.html",
            context={
                "heading": "<script>alert('xss')</script>Xin chào",
                "body": "Nội dung chứa <img src=x onerror=alert(1)>",
                "action_url": "javascript:alert(document.cookie)",
                "action_label": "Mở ngay",
                "note": f"Token: {secret_token}",
            },
        )

    assert len(transport.sent) == 1
    assert "\r" not in rendered.subject and "\n" not in rendered.subject
    assert "<script>" not in rendered.html_body
    assert "&lt;script&gt;" in rendered.html_body
    assert "<img " not in rendered.html_body
    assert "javascript:" not in rendered.html_body

    # Logs MUST mask email and NEVER contain raw recipient or secret token
    log_dump = str(logs)
    assert "victim.user@example.com" not in log_dump
    assert secret_token not in log_dump
    assert "v***@example.com" in log_dump

    # Path traversal template name rejected
    with pytest.raises(ValueError, match="path separators"):
        mailer.render(
            to_email="user@example.com",
            subject="Test",
            template_name="../secrets/db_password",
            context={},
        )
