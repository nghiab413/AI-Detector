"""Shared pytest fixtures and test Settings builder."""

import os
from pathlib import Path

from pydantic import SecretStr

from app.core.config import Settings

CANARY_DB_PASS = "canary_db_pass_9x7k2m4p"
CANARY_REDIS_PASS = "canary_redis_pass_3v8n5q1r"
CANARY_JWT_SECRET = "canary_jwt_secret_a1b2c3d4e5f6g7h8i9j0k1l2m3n4"  # gitleaks:allow
CANARY_RUSTFS_KEY = "canary_rustfs_access_key_11"
CANARY_RUSTFS_SECRET = "canary_rustfs_secret_key_8f9e0d1c"
CANARY_DEEPSEEK_KEY = "sk-canary-deepseek-key-7z6y5x4w3v2u1t"  # gitleaks:allow

# Provide fallback test env vars when running outside Docker (/run/secrets absent).
if not Path("/run/secrets").is_dir():
    os.environ.setdefault("APP_ENV", "test")
    os.environ.setdefault("DB_PASSWORD", CANARY_DB_PASS)
    os.environ.setdefault("REDIS_PASSWORD", CANARY_REDIS_PASS)
    os.environ.setdefault("JWT_SECRET", CANARY_JWT_SECRET)
    os.environ.setdefault("RUSTFS_APP_ACCESS_KEY", CANARY_RUSTFS_KEY)
    os.environ.setdefault("RUSTFS_APP_SECRET_KEY", CANARY_RUSTFS_SECRET)
    os.environ.setdefault("DEEPSEEK_API_KEY", CANARY_DEEPSEEK_KEY)


def make_test_settings(**overrides: object) -> Settings:
    """Create an isolated validated Settings instance for tests."""
    defaults: dict[str, object] = {
        "app_env": "test",
        "app_version": "0.1.0-test",
        "public_origin": "https://localhost",
        "allowed_origins": ["https://localhost"],
        "postgres_host": "postgres",
        "postgres_port": 5432,
        "postgres_db": "aidetector",
        "postgres_user": "aidetector",
        "db_password": SecretStr(CANARY_DB_PASS),
        "redis_password": SecretStr(CANARY_REDIS_PASS),
        "jwt_secret": SecretStr(CANARY_JWT_SECRET),
        "rustfs_app_access_key": SecretStr(CANARY_RUSTFS_KEY),
        "rustfs_app_secret_key": SecretStr(CANARY_RUSTFS_SECRET),
        "deepseek_api_key": SecretStr(CANARY_DEEPSEEK_KEY),
        "max_request_body_bytes": 4096,
        "request_timeout_seconds": 2.0,
    }
    defaults.update(overrides)
    return Settings(_secrets_dir=None, **defaults)  # type: ignore[arg-type]
