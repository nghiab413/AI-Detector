"""Password hashing (Argon2id), JWT access tokens (fixed HS256), and refresh/CSRF primitives."""

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from jwt import InvalidTokenError

from app.core.config import Settings

JWT_ALGORITHM = "HS256"

# Curated common passwords (>= 12 chars or common base patterns) blocked on registration.
COMMON_PASSWORDS: frozenset[str] = frozenset(
    {
        "123456789012",
        "1234567890123",
        "12345678901234",
        "123456789012345",
        "password1234",
        "password12345",
        "password123456",
        "password!123",
        "qwertyuiop12",
        "qwerty123456",
        "iloveyou1234",
        "admin1234567",
        "administrator",
        "welcome12345",
        "letmein12345",
        "aaaaaaaaaaaa",
        "000000000000",
        "111111111111",
        "abcdefghijkl",
        "qwertyuiopas",
        "passw0rd1234",
        "matkhau12345",
        "matkhau123456",
        "vietnam12345",
    }
)


@dataclass(frozen=True, slots=True)
class AccessTokenClaims:
    """Validated claims extracted from an access JWT."""

    user_id: uuid.UUID
    jti: str
    issued_at: datetime
    expires_at: datetime


def is_common_password(password: str) -> bool:
    """Return True if password matches known weak/common passwords or single-char repetition."""
    lowered = password.lower()
    if lowered in COMMON_PASSWORDS:
        return True
    if len(set(lowered)) <= 2:
        return True
    return False


class PasswordService:
    """Argon2id password hashing and constant-time dummy verification."""

    def __init__(self, settings: Settings) -> None:
        self._hasher = PasswordHasher(
            time_cost=settings.argon2_time_cost,
            memory_cost=settings.argon2_memory_cost,
            parallelism=settings.argon2_parallelism,
            hash_len=32,
            salt_len=16,
            type=Type.ID,
        )
        self._dummy_hash = self._hasher.hash("dummy-constant-time-sentinel-value")

    def hash_password(self, password: str) -> str:
        """Hash a password using Argon2id."""
        return str(self._hasher.hash(password))

    def verify_password(self, password: str, password_hash: str) -> bool:
        """Verify password against stored Argon2id hash."""
        try:
            return bool(self._hasher.verify(password_hash, password))
        except (VerifyMismatchError, InvalidHashError, VerificationError):
            return False

    def verify_dummy(self, password: str) -> None:
        """Run Argon2id verification against a dummy hash to equalize timing."""
        try:
            self._hasher.verify(self._dummy_hash, password)
        except (VerifyMismatchError, VerificationError):
            pass


class TokenService:
    """JWT access token issuer/verifier with fixed HS256 and strict claim checks."""

    def __init__(self, settings: Settings) -> None:
        self._secret = settings.jwt_secret.get_secret_value()
        self._issuer = settings.jwt_issuer
        self._audience = settings.jwt_audience
        self._access_ttl_seconds = settings.jwt_access_ttl_minutes * 60
        self._clock_skew = settings.jwt_clock_skew_seconds

    @property
    def access_ttl_seconds(self) -> int:
        """Configured access token lifetime in seconds."""
        return self._access_ttl_seconds

    def create_access_token(self, *, user_id: uuid.UUID, now: datetime | None = None) -> str:
        """Issue a signed HS256 JWT containing all required claims."""
        issued = now or datetime.now(UTC)
        expires = issued + timedelta(seconds=self._access_ttl_seconds)
        payload = {
            "iss": self._issuer,
            "aud": self._audience,
            "sub": str(user_id),
            "iat": int(issued.timestamp()),
            "nbf": int(issued.timestamp()),
            "exp": int(expires.timestamp()),
            "jti": str(uuid.uuid4()),
            "typ": "access",
        }
        return str(jwt.encode(payload, self._secret, algorithm=JWT_ALGORITHM))

    def verify_access_token(self, token: str) -> AccessTokenClaims:
        """Verify JWT signature (HS256 only), required claims, and typ=='access'."""
        try:
            header = jwt.get_unverified_header(token)
        except InvalidTokenError as exc:
            raise ValueError("INVALID_TOKEN") from exc

        if header.get("alg") != JWT_ALGORITHM:
            raise ValueError("INVALID_ALGORITHM")

        try:
            payload = jwt.decode(
                token,
                self._secret,
                algorithms=[JWT_ALGORITHM],
                audience=self._audience,
                issuer=self._issuer,
                leeway=self._clock_skew,
                options={
                    "require": ["iss", "aud", "sub", "iat", "nbf", "exp", "jti", "typ"],
                    "verify_signature": True,
                    "verify_exp": True,
                    "verify_nbf": True,
                    "verify_iat": True,
                    "verify_aud": True,
                    "verify_iss": True,
                },
            )
        except jwt.ExpiredSignatureError as exc:
            raise ValueError("TOKEN_EXPIRED") from exc
        except InvalidTokenError as exc:
            raise ValueError("INVALID_TOKEN") from exc

        if payload.get("typ") != "access":
            raise ValueError("INVALID_TOKEN_TYPE")

        try:
            user_id = uuid.UUID(str(payload["sub"]))
            jti = str(payload["jti"])
            uuid.UUID(jti)
            issued_at = datetime.fromtimestamp(int(payload["iat"]), tz=UTC)
            expires_at = datetime.fromtimestamp(int(payload["exp"]), tz=UTC)
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError("INVALID_CLAIMS") from exc

        return AccessTokenClaims(
            user_id=user_id,
            jti=jti,
            issued_at=issued_at,
            expires_at=expires_at,
        )


def generate_refresh_token() -> str:
    """Generate a high-entropy (>= 256-bit) opaque refresh token."""
    return secrets.token_urlsafe(48)


def hash_refresh_token(raw_token: str) -> str:
    """Hash a refresh token with SHA-256 hex for database storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_csrf_token() -> str:
    """Generate a 256-bit CSRF double-submit token."""
    return secrets.token_urlsafe(32)


def constant_time_equals(left: str, right: str) -> bool:
    """Compare two secret strings in constant time."""
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))
