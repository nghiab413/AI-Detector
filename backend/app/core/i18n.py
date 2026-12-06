"""Pure-Python backend internationalization helpers (`vi` and `en` only)."""

from __future__ import annotations

import json
import math
from contextvars import ContextVar, Token
from functools import lru_cache
from pathlib import Path
from typing import Final

SUPPORTED_LOCALES: Final[tuple[str, str]] = ("vi", "en")
DEFAULT_LOCALE: Final[str] = "vi"

_CATALOG_DIR: Final[Path] = Path(__file__).resolve().parent.parent / "i18n" / "catalog"
_CATALOG_FILES: Final[dict[str, Path]] = {
    "vi": _CATALOG_DIR / "vi.json",
    "en": _CATALOG_DIR / "en.json",
}

_MAX_ACCEPT_LANG_LEN: Final[int] = 256
_MAX_ACCEPT_LANG_ITEMS: Final[int] = 16
_MAX_LOCALE_TAG_LEN: Final[int] = 64

_locale_ctx: ContextVar[str] = ContextVar("aidetector_request_locale", default=DEFAULT_LOCALE)


def _has_control_or_path_chars(value: str) -> bool:
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        return True
    return any(tok in value for tok in ("/", "\\", ".."))


def normalize_locale(raw: str | None, *, default: str = DEFAULT_LOCALE) -> str:
    """Normalize any user/header locale tag to a whitelisted locale (`vi` or `en`)."""
    safe_default = default if default in SUPPORTED_LOCALES else DEFAULT_LOCALE
    if not raw or not isinstance(raw, str):
        return safe_default
    cleaned = raw.strip()
    if not cleaned or len(cleaned) > _MAX_LOCALE_TAG_LEN or _has_control_or_path_chars(cleaned):
        return safe_default
    normalized = cleaned.lower().replace("-", "_")
    primary = normalized.split("_", 1)[0]
    if primary in SUPPORTED_LOCALES:
        return primary
    return safe_default


def parse_accept_language(header_value: str | None, *, default: str = DEFAULT_LOCALE) -> str:
    """Safely parse HTTP Accept-Language header with q-weights into `vi` or `en`."""
    safe_default = default if default in SUPPORTED_LOCALES else DEFAULT_LOCALE
    if not header_value or not isinstance(header_value, str):
        return safe_default
    if len(header_value) > _MAX_ACCEPT_LANG_LEN or _has_control_or_path_chars(header_value):
        return safe_default

    candidates: list[tuple[float, int, str]] = []
    parts = header_value.split(",")[:_MAX_ACCEPT_LANG_ITEMS]
    for index, raw_item in enumerate(parts):
        item = raw_item.strip()
        if not item:
            continue
        tag_part, *params = item.split(";")
        lang_tag = tag_part.strip()
        if not lang_tag or lang_tag == "*":
            continue

        quality = 1.0
        invalid_quality = False
        for param in params[:4]:
            key, sep, val = param.strip().partition("=")
            if sep and key.strip().lower() == "q":
                try:
                    parsed_q = float(val.strip())
                except ValueError:
                    invalid_quality = True
                    break
                if not math.isfinite(parsed_q) or parsed_q < 0.0 or parsed_q > 1.0:
                    invalid_quality = True
                    break
                quality = parsed_q
        if invalid_quality or quality == 0.0:
            continue

        primary = lang_tag.lower().replace("-", "_").split("_", 1)[0]
        if primary in SUPPORTED_LOCALES:
            candidates.append((quality, -index, primary))

    if not candidates:
        return safe_default
    candidates.sort(reverse=True)
    return candidates[0][2]


def resolve_locale(
    *,
    explicit_locale: str | None = None,
    user_locale: str | None = None,
    accept_language: str | None = None,
    default: str = DEFAULT_LOCALE,
) -> str:
    """Resolve effective locale: explicit -> user profile -> Accept-Language -> default."""
    safe_default = normalize_locale(default, default=DEFAULT_LOCALE)
    if explicit_locale:
        candidate = normalize_locale(explicit_locale, default="")
        if candidate in SUPPORTED_LOCALES:
            return candidate
    if user_locale:
        candidate = normalize_locale(user_locale, default="")
        if candidate in SUPPORTED_LOCALES:
            return candidate
    if accept_language:
        return parse_accept_language(accept_language, default=safe_default)
    return safe_default


def set_current_locale(locale: str | None) -> Token[str]:
    """Bind a whitelisted request locale into the current async context."""
    return _locale_ctx.set(normalize_locale(locale))


def reset_current_locale(token: Token[str]) -> None:
    """Restore previous context locale."""
    _locale_ctx.reset(token)


def get_current_locale() -> str:
    """Return active context locale (`vi` or `en`)."""
    return _locale_ctx.get()


@lru_cache(maxsize=4)
def get_error_catalog(locale: str) -> dict[str, str]:
    """Load cached localized message catalog for `vi` or `en` using static safe paths."""
    safe_locale = normalize_locale(locale)
    path = _CATALOG_FILES[safe_locale]
    if not path.is_file():
        return {}
    raw_data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw_data, dict):
        return {}
    return {str(k): str(v) for k, v in raw_data.items()}


def translate_error_message(
    *,
    code: str,
    locale: str | None = None,
    message_key: str | None = None,
    message_params: dict[str, str | int] | None = None,
    fallback: str | None = None,
) -> str:
    """Translate an application error code or message_key without changing the error code."""
    safe_locale = normalize_locale(locale or get_current_locale())
    catalog = get_error_catalog(safe_locale)

    template: str | None = None
    if message_key and message_key in catalog:
        template = catalog[message_key]
    elif code in catalog:
        # Preserve specific domain message in default Vietnamese if no granular message_key exists.
        if safe_locale == DEFAULT_LOCALE and fallback and message_key is None:
            return fallback
        template = catalog[code]

    if template is None:
        return fallback or catalog.get("INTERNAL_ERROR", "Internal error.")

    if message_params:
        safe_params = {k: str(v) for k, v in message_params.items()}
        try:
            return template.format(**safe_params)
        except (KeyError, ValueError, IndexError):
            return template
    return template


def translate_validation_detail(
    *,
    err_type: str,
    ctx: dict[str, object] | None = None,
    locale: str | None = None,
    fallback: str | None = None,
) -> str:
    """Return a safe, localized validation detail message without leaking raw input."""
    safe_locale = normalize_locale(locale or get_current_locale())
    catalog = get_error_catalog(safe_locale)
    key = f"VALIDATION.{err_type}"
    template = catalog.get(key) or catalog.get("VALIDATION.default")
    if not template:
        return fallback or "Invalid value."

    safe_ctx: dict[str, str] = {}
    if ctx:
        for k, v in ctx.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                safe_ctx[k] = str(v)
            elif k in ("expected", "pattern") and isinstance(v, str) and len(v) <= 64:
                safe_ctx[k] = v

    try:
        return template.format(**safe_ctx)
    except (KeyError, ValueError, IndexError):
        return catalog.get("VALIDATION.default", fallback or "Invalid value.")
