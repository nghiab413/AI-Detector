"""Unit tests for Argon2id, common password filtering, and strict JWT verification."""

import base64
import json
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.security import (
    JWT_ALGORITHM,
    PasswordService,
    TokenService,
    constant_time_equals,
    generate_csrf_token,
    generate_refresh_token,
    hash_refresh_token,
    is_common_password,
)
from tests.conftest import make_test_settings


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def test_argon2id_hash_verify_and_dummy() -> None:
    """PasswordService uses Argon2id, handles Unicode, and fails cleanly on invalid hashes."""
    settings = make_test_settings(argon2_time_cost=1, argon2_memory_cost=8192, argon2_parallelism=1)
    svc = PasswordService(settings)

    pw = "MậtKhẩuTiếngViệt🔐2026!"
    hashed = svc.hash_password(pw)
    assert hashed.startswith("$argon2id$")
    assert svc.verify_password(pw, hashed) is True
    assert svc.verify_password("wrong-password-1234", hashed) is False
    assert svc.verify_password(pw, "not-a-valid-hash") is False
    svc.verify_dummy("any-candidate-password")


def test_common_password_detector() -> None:
    """Common passwords and repetitive strings are blocked; strong passphrases pass."""
    assert is_common_password("password1234") is True
    assert is_common_password("PASSWORD1234") is True
    assert is_common_password("aaaaaaaaaaaa") is True
    assert is_common_password("abababababab") is True
    assert is_common_password("Tr0i-Dep-Khong-May-2026!") is False


def test_jwt_issue_and_verify_happy_path() -> None:
    """Issued HS256 access token verifies cleanly with all required claims."""
    settings = make_test_settings()
    tokens = TokenService(settings)
    uid = uuid.uuid4()

    encoded = tokens.create_access_token(user_id=uid)
    claims = tokens.verify_access_token(encoded)
    assert claims.user_id == uid
    assert claims.expires_at > claims.issued_at


def test_jwt_rejects_expired_nbf_bad_sig_alg_none_and_claim_tampering() -> None:
    """TokenService blocks expired, future nbf, bad signature, alg=none, HS<->RS, bad claims."""
    settings = make_test_settings()
    tokens = TokenService(settings)
    secret = settings.jwt_secret.get_secret_value()
    uid = uuid.uuid4()
    now = datetime.now(UTC)

    # Expired token
    expired = tokens.create_access_token(user_id=uid, now=now - timedelta(hours=1))
    with pytest.raises(ValueError, match="TOKEN_EXPIRED"):
        tokens.verify_access_token(expired)

    # Future nbf beyond clock skew
    future = tokens.create_access_token(user_id=uid, now=now + timedelta(minutes=5))
    with pytest.raises(ValueError, match="INVALID_TOKEN"):
        tokens.verify_access_token(future)

    # Wrong signature
    bad_sig = jwt.encode(
        {
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "sub": str(uid),
            "iat": int(now.timestamp()),
            "nbf": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=10)).timestamp()),
            "jti": str(uuid.uuid4()),
            "typ": "access",
        },
        "completely_different_signing_secret_0123456789",
        algorithm=JWT_ALGORITHM,
    )
    with pytest.raises(ValueError, match="INVALID_TOKEN"):
        tokens.verify_access_token(bad_sig)

    # alg=none attack
    header_none = _b64url(json.dumps({"alg": "none", "typ": "JWT"}).encode())
    payload_none = _b64url(
        json.dumps(
            {
                "iss": settings.jwt_issuer,
                "aud": settings.jwt_audience,
                "sub": str(uid),
                "iat": int(now.timestamp()),
                "nbf": int(now.timestamp()),
                "exp": int((now + timedelta(minutes=10)).timestamp()),
                "jti": str(uuid.uuid4()),
                "typ": "access",
            }
        ).encode()
    )
    with pytest.raises(ValueError, match="INVALID_ALGORITHM"):
        tokens.verify_access_token(f"{header_none}.{payload_none}.")

    # Algorithm confusion (HS256 -> RS256 header spoofed)
    header_rs = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    with pytest.raises(ValueError, match="INVALID_ALGORITHM"):
        tokens.verify_access_token(f"{header_rs}.{payload_none}.fakesig")

    # Wrong typ ("refresh" used as access)
    wrong_typ = jwt.encode(
        {
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "sub": str(uid),
            "iat": int(now.timestamp()),
            "nbf": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=10)).timestamp()),
            "jti": str(uuid.uuid4()),
            "typ": "refresh",
        },
        secret,
        algorithm=JWT_ALGORITHM,
    )
    with pytest.raises(ValueError, match="INVALID_TOKEN_TYPE"):
        tokens.verify_access_token(wrong_typ)

    # Wrong iss / aud / missing jti / non-UUID sub
    for mutated in (
        {"iss": "evil-issuer"},
        {"aud": "other-api"},
        {"sub": "not-a-uuid"},
    ):
        body: dict[str, object] = {
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "sub": str(uid),
            "iat": int(now.timestamp()),
            "nbf": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=10)).timestamp()),
            "jti": str(uuid.uuid4()),
            "typ": "access",
        }
        body.update(mutated)
        crafted = jwt.encode(body, secret, algorithm=JWT_ALGORITHM)
        with pytest.raises(ValueError):
            tokens.verify_access_token(crafted)

    # Missing required claim (jti)
    missing_jti = jwt.encode(
        {
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "sub": str(uid),
            "iat": int(now.timestamp()),
            "nbf": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=10)).timestamp()),
            "typ": "access",
        },
        secret,
        algorithm=JWT_ALGORITHM,
    )
    with pytest.raises(ValueError, match="INVALID_TOKEN"):
        tokens.verify_access_token(missing_jti)


def test_refresh_and_csrf_primitives() -> None:
    """Refresh tokens have >= 256-bit entropy and hash deterministically to 64 hex chars."""
    raw = generate_refresh_token()
    assert len(raw) >= 43
    digest = hash_refresh_token(raw)
    assert len(digest) == 64
    assert digest != raw
    assert constant_time_equals(digest, hash_refresh_token(raw)) is True
    assert constant_time_equals(generate_csrf_token(), "different") is False
