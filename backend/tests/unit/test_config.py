"""Unit tests for strict configuration loading and secret masking."""

from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from tests.conftest import (
    CANARY_DB_PASS,
    CANARY_DEEPSEEK_KEY,
    CANARY_JWT_SECRET,
    CANARY_REDIS_PASS,
    CANARY_RUSTFS_KEY,
    CANARY_RUSTFS_SECRET,
    make_test_settings,
)


def test_missing_required_secret_fails_startup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """App refuses to initialize Settings when mandatory secrets are missing."""
    for var in (
        "DB_PASSWORD",
        "REDIS_PASSWORD",
        "JWT_SECRET",
        "RUSTFS_APP_ACCESS_KEY",
        "RUSTFS_APP_SECRET_KEY",
        "DEEPSEEK_API_KEY",
    ):
        monkeypatch.delenv(var, raising=False)

    with pytest.raises(ValidationError):
        Settings(_secrets_dir=str(tmp_path))


def test_short_or_low_entropy_jwt_secret_rejected() -> None:
    """JWT secrets shorter than 32 chars or with trivial entropy are rejected."""
    with pytest.raises(ValidationError, match="at least 32"):
        make_test_settings(jwt_secret=SecretStr("short_key_123"))

    with pytest.raises(ValidationError, match="entropy"):
        make_test_settings(jwt_secret=SecretStr("a" * 40))


def test_short_credential_secret_rejected() -> None:
    """Required credential secrets shorter than minimum length fail validation."""
    with pytest.raises(ValidationError, match="at least 8"):
        make_test_settings(db_password=SecretStr("tiny"))


def test_prod_rejects_placeholder_secret_and_wildcard_cors() -> None:
    """Production mode refuses placeholder secrets and wildcard CORS origins."""
    with pytest.raises(ValidationError, match="placeholder"):
        make_test_settings(
            app_env="prod",
            deepseek_api_key=SecretStr("replace-with-deepseek-api-key"),
        )

    with pytest.raises(ValidationError, match="wildcard"):
        make_test_settings(app_env="prod", allowed_origins=["*"])


def test_settings_repr_and_str_never_leak_secrets() -> None:
    """repr(settings) and str(settings) must never expose any secret canary."""
    settings = make_test_settings()
    rendered = f"{settings!r}\n{settings!s}"
    for canary in (
        CANARY_DB_PASS,
        CANARY_REDIS_PASS,
        CANARY_JWT_SECRET,
        CANARY_RUSTFS_KEY,
        CANARY_RUSTFS_SECRET,
        CANARY_DEEPSEEK_KEY,
    ):
        assert canary not in rendered


def test_settings_loads_secrets_from_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Settings loads Docker-style secret files from secrets_dir."""
    for var in (
        "DB_PASSWORD",
        "REDIS_PASSWORD",
        "JWT_SECRET",
        "RUSTFS_APP_ACCESS_KEY",
        "RUSTFS_APP_SECRET_KEY",
        "DEEPSEEK_API_KEY",
    ):
        monkeypatch.delenv(var, raising=False)

    secrets_map = {
        "db_password": "file_db_password_98765",
        "redis_password": "file_redis_password_98765",
        "jwt_secret": "file_jwt_secret_0123456789abcdef0123456789",
        "rustfs_app_access_key": "file_rustfs_access",
        "rustfs_app_secret_key": "file_rustfs_secret_98765",
        "deepseek_api_key": "sk-file-deepseek-9876543210",
    }
    for name, value in secrets_map.items():
        (tmp_path / name).write_text(value, encoding="utf-8")

    loaded = Settings(_secrets_dir=str(tmp_path))
    assert loaded.db_password.get_secret_value() == secrets_map["db_password"]
    assert "file_db_password_98765" in loaded.build_database_url()
    assert loaded.build_database_url(database_override="aidetector_test").endswith(
        "/aidetector_test"
    )
