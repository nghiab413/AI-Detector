"""Async SMTP mailer with Jinja2 autoescape, header-injection guard & privacy-safe logging."""

import re
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path
from typing import Protocol

import aiosmtplib
import structlog
from jinja2 import (
    Environment,
    FileSystemLoader,
    StrictUndefined,
    Template,
    TemplateNotFound,
    select_autoescape,
)

from app.core.config import Settings
from app.core.i18n import DEFAULT_LOCALE, normalize_locale

logger = structlog.get_logger(__name__)

_TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates" / "emails"
_LOCALE_FOLDER_MAP: dict[str, str] = {"vi": "vi", "en": "en"}
_SAFE_TEMPLATE_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_CRLF_RE = re.compile(r"[\r\n\x00]+")
_EMAIL_BASIC_RE = re.compile(r"^[^\s@\r\n]+@[^\s@\r\n]+\.[^\s@\r\n]+$")
_ALLOWED_ACTION_SCHEMES = ("https://", "http://")


def mask_email(email: str) -> str:
    """Mask email local part before logging so raw PII never appears in logs."""
    cleaned = _CRLF_RE.sub("", email).strip()
    local, sep, domain = cleaned.partition("@")
    if not sep or not local or not domain:
        return "***"
    prefix = local[0]
    return f"{prefix}***@{domain}"


def sanitize_header_value(raw: str, *, max_len: int = 200) -> str:
    """Strip CR, LF, and NUL characters to prevent SMTP header injection."""
    collapsed = _CRLF_RE.sub(" ", raw).strip()
    return " ".join(collapsed.split())[:max_len]


def validate_recipient_email(raw: str) -> str:
    """Reject recipient addresses containing CR/LF/NUL or invalid email syntax."""
    if any(ch in raw for ch in ("\r", "\n", "\x00")):
        raise ValueError("Recipient email contains forbidden control characters")
    candidate = raw.strip()
    if len(candidate) > 320 or not _EMAIL_BASIC_RE.match(candidate):
        raise ValueError("Invalid recipient email address")
    return candidate


def _sanitize_context(context: dict[str, object]) -> dict[str, object]:
    """Sanitize action URLs against javascript:/data: schemes while preserving Jinja escaping."""
    safe: dict[str, object] = {}
    for key, val in context.items():
        if key == "action_url" and isinstance(val, str):
            trimmed = _CRLF_RE.sub("", val).strip()
            safe[key] = trimmed if trimmed.startswith(_ALLOWED_ACTION_SCHEMES) else ""
        else:
            safe[key] = val
    return safe


@dataclass(frozen=True, slots=True)
class RenderedEmail:
    """Rendered email message ready for SMTP transport."""

    to_email: str
    subject: str
    html_body: str
    text_body: str


class EmailTransport(Protocol):
    """Pluggable async SMTP transport interface for real Mailpit/SMTP or fake tests."""

    async def send_message(self, message: EmailMessage) -> None:
        """Deliver a MIME EmailMessage asynchronously."""
        ...


class AioSmtpTransport:
    """Real async SMTP transport powered by `aiosmtplib`."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def send_message(self, message: EmailMessage) -> None:
        password = (
            self._settings.smtp_password.get_secret_value()
            if self._settings.smtp_password is not None
            else None
        )
        await aiosmtplib.send(
            message,
            hostname=self._settings.smtp_host,
            port=self._settings.smtp_port,
            username=self._settings.smtp_username,
            password=password,
            use_tls=self._settings.smtp_use_tls,
            start_tls=self._settings.smtp_starttls,
            timeout=self._settings.smtp_timeout_seconds,
        )


class MailerService:
    """Renders autoescaped Vietnamese email templates and delivers via async SMTP."""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: EmailTransport | None = None,
        templates_dir: Path | None = None,
    ) -> None:
        self._settings = settings
        self._transport = transport or AioSmtpTransport(settings)
        self._env = Environment(
            loader=FileSystemLoader(str(templates_dir or _TEMPLATES_DIR)),
            autoescape=select_autoescape(enabled_extensions=("html", "xml"), default=True),
            undefined=StrictUndefined,
        )

    def _resolve_template(self, template_name: str, *, locale: str) -> tuple[Template, str]:
        if "/" in template_name or "\\" in template_name or ".." in template_name:
            raise ValueError("Template name must not contain path separators")
        if not _SAFE_TEMPLATE_NAME_RE.match(template_name):
            raise ValueError("Template name contains unsupported characters")

        safe_locale = normalize_locale(locale, default=DEFAULT_LOCALE)
        folder = _LOCALE_FOLDER_MAP[safe_locale]
        candidates: list[tuple[str, str]] = [(f"{folder}/{template_name}", safe_locale)]
        if safe_locale != DEFAULT_LOCALE:
            default_folder = _LOCALE_FOLDER_MAP[DEFAULT_LOCALE]
            candidates.append((f"{default_folder}/{template_name}", DEFAULT_LOCALE))
        candidates.append((template_name, safe_locale))

        for rel_path, resolved_locale in candidates:
            try:
                return self._env.get_template(rel_path), resolved_locale
            except TemplateNotFound:
                continue
        raise TemplateNotFound(template_name)

    def render(
        self,
        *,
        to_email: str,
        subject: str,
        template_name: str,
        context: dict[str, object],
        text_fallback: str | None = None,
        locale: str | None = None,
    ) -> RenderedEmail:
        """Validate recipient, neutralize header injection, and render autoescaped HTML."""
        clean_to = validate_recipient_email(to_email)
        clean_subject = sanitize_header_value(subject, max_len=180)
        if not clean_subject:
            raise ValueError("Email subject cannot be empty")

        safe_locale = normalize_locale(locale, default=DEFAULT_LOCALE)
        template, resolved_locale = self._resolve_template(template_name, locale=safe_locale)
        safe_ctx = _sanitize_context(context)
        html_body = template.render(subject=clean_subject, lang=resolved_locale, **safe_ctx)
        plain = text_fallback or str(safe_ctx.get("body", clean_subject))
        return RenderedEmail(
            to_email=clean_to,
            subject=clean_subject,
            html_body=html_body,
            text_body=plain,
        )

    async def send_templated_email(
        self,
        *,
        to_email: str,
        subject: str,
        template_name: str,
        context: dict[str, object],
        text_fallback: str | None = None,
        locale: str | None = None,
    ) -> RenderedEmail:
        """Render and send a templated email, logging ONLY masked recipient & template name."""
        safe_locale = normalize_locale(locale, default=DEFAULT_LOCALE)
        rendered = self.render(
            to_email=to_email,
            subject=subject,
            template_name=template_name,
            context=context,
            text_fallback=text_fallback,
            locale=safe_locale,
        )
        msg = EmailMessage()
        from_name = sanitize_header_value(self._settings.smtp_from_name, max_len=80)
        from_email = validate_recipient_email(self._settings.smtp_from_email)
        msg["From"] = formataddr((from_name, from_email))
        msg["To"] = rendered.to_email
        msg["Subject"] = rendered.subject
        msg.set_content(rendered.text_body)
        msg.add_alternative(rendered.html_body, subtype="html")

        await self._transport.send_message(msg)
        logger.info(
            "email_sent",
            recipient_masked=mask_email(rendered.to_email),
            template=template_name,
            locale=safe_locale,
            subject_len=len(rendered.subject),
        )
        return rendered
