"""OAuth 2.0 PKCE helpers, Google OIDC JWKS verifier, and Facebook Graph client."""

import base64
import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlencode

import httpx
import jwt
import structlog
from jwt import InvalidTokenError
from jwt.algorithms import RSAAlgorithm

from app.core.config import Settings
from app.schemas.oauth import OAuthProviderName

logger = structlog.get_logger(__name__)

_GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105
_GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
_GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")

_FACEBOOK_AUTH_URL = "https://www.facebook.com/v21.0/dialog/oauth"
_FACEBOOK_TOKEN_URL = "https://graph.facebook.com/v21.0/oauth/access_token"  # noqa: S105
_FACEBOOK_ME_URL = "https://graph.facebook.com/v21.0/me"


class OAuthUpstreamError(Exception):
    """Raised when provider token exchange or identity verification fails."""

    def __init__(self, reason_code: str) -> None:
        super().__init__(reason_code)
        self.reason_code = reason_code


@dataclass(frozen=True, slots=True)
class OAuthVerifiedProfile:
    """Verified identity extracted from Google OIDC ID Token or Facebook Graph."""

    provider: OAuthProviderName
    subject: str
    email: str | None
    email_verified: bool
    display_name: str | None = None


class OAuthProviderClient(Protocol):
    """Provider abstraction allowing FakeOAuthProvider substitution in automated tests."""

    def build_authorize_url(
        self,
        *,
        provider: OAuthProviderName,
        redirect_uri: str,
        state: str,
        nonce: str,
        code_challenge: str,
    ) -> str:
        """Build external authorization URL for `provider`."""

    async def exchange_and_verify(
        self,
        *,
        provider: OAuthProviderName,
        code: str,
        redirect_uri: str,
        code_verifier: str,
        expected_nonce: str,
    ) -> OAuthVerifiedProfile:
        """Exchange authorization code for verified user identity (never returning tokens)."""


def generate_pkce_pair() -> tuple[str, str]:
    """Generate RFC 7636 PKCE `(code_verifier, code_challenge)` pair with S256."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def compute_facebook_appsecret_proof(*, access_token: str, app_secret: str) -> str:
    """Compute Meta Graph `appsecret_proof = HMAC-SHA256(access_token, app_secret)`."""
    return hmac.new(
        app_secret.encode("utf-8"),
        access_token.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def verify_google_id_token(
    *,
    id_token: str,
    jwks_payload: dict[str, Any],
    client_id: str,
    expected_nonce: str,
    leeway_seconds: int = 10,
) -> OAuthVerifiedProfile:
    """Verify Google OIDC RS256 ID Token signature, iss, aud, exp, nonce, & email_verified."""
    try:
        header = jwt.get_unverified_header(id_token)
    except InvalidTokenError as exc:
        raise OAuthUpstreamError("invalid_id_token_header") from exc

    alg = str(header.get("alg") or "")
    kid = header.get("kid")
    if alg != "RS256" or not isinstance(kid, str) or not kid:
        raise OAuthUpstreamError("invalid_id_token_alg")

    raw_keys = jwks_payload.get("keys")
    if not isinstance(raw_keys, list):
        raise OAuthUpstreamError("invalid_jwks_payload")

    matching_jwk = next(
        (k for k in raw_keys if isinstance(k, dict) and k.get("kid") == kid),
        None,
    )
    if matching_jwk is None:
        raise OAuthUpstreamError("jwks_kid_not_found")

    try:
        public_key: Any = RSAAlgorithm.from_jwk(matching_jwk)
        claims = jwt.decode(
            id_token,
            key=public_key,
            algorithms=["RS256"],
            audience=client_id,
            issuer=_GOOGLE_ISSUERS,
            leeway=leeway_seconds,
            options={"require": ["exp", "iss", "aud", "sub"]},
        )
    except (InvalidTokenError, ValueError, TypeError) as exc:
        raise OAuthUpstreamError("invalid_id_token_signature") from exc

    token_nonce = claims.get("nonce")
    if not isinstance(token_nonce, str) or not hmac.compare_digest(token_nonce, expected_nonce):
        raise OAuthUpstreamError("invalid_id_token_nonce")

    subject = str(claims.get("sub") or "").strip()
    if not subject:
        raise OAuthUpstreamError("missing_oidc_sub")

    raw_email = claims.get("email")
    email = raw_email.strip().lower() if isinstance(raw_email, str) and raw_email.strip() else None
    email_verified = claims.get("email_verified") is True
    raw_name = claims.get("name")
    display_name = (
        raw_name.strip()[:120] if isinstance(raw_name, str) and raw_name.strip() else None
    )

    return OAuthVerifiedProfile(
        provider="google",
        subject=subject,
        email=email,
        email_verified=email_verified,
        display_name=display_name,
    )


class HttpOAuthProviderClient:
    """Production HTTPS OAuth client using `httpx` and JWKS TTL cache (backend egress only)."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._jwks_cache: dict[str, Any] | None = None
        self._jwks_expires_at: float = 0.0

    def _require_google_creds(self) -> tuple[str, str]:
        if (
            not self._settings.oauth_google_enabled()
            or not self._settings.oauth_google_client_id
            or self._settings.oauth_google_client_secret is None
        ):
            raise OAuthUpstreamError("provider_disabled")
        return (
            self._settings.oauth_google_client_id,
            self._settings.oauth_google_client_secret.get_secret_value(),
        )

    def _require_facebook_creds(self) -> tuple[str, str]:
        if (
            not self._settings.oauth_facebook_enabled()
            or not self._settings.oauth_facebook_app_id
            or self._settings.oauth_facebook_app_secret is None
        ):
            raise OAuthUpstreamError("provider_disabled")
        return (
            self._settings.oauth_facebook_app_id,
            self._settings.oauth_facebook_app_secret.get_secret_value(),
        )

    def build_authorize_url(
        self,
        *,
        provider: OAuthProviderName,
        redirect_uri: str,
        state: str,
        nonce: str,
        code_challenge: str,
    ) -> str:
        """Construct Google OIDC or Facebook Graph authorize redirect URL with PKCE S256."""
        if provider == "google":
            client_id, _ = self._require_google_creds()
            params = {
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": "openid email profile",
                "state": state,
                "nonce": nonce,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
            }
            return f"{_GOOGLE_AUTH_URL}?{urlencode(params)}"

        app_id, _ = self._require_facebook_creds()
        params = {
            "client_id": app_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "email,public_profile",
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        return f"{_FACEBOOK_AUTH_URL}?{urlencode(params)}"

    async def _fetch_google_jwks(
        self, client: httpx.AsyncClient, *, force_refresh: bool = False
    ) -> dict[str, Any]:
        now_mono = time.monotonic()
        if not force_refresh and self._jwks_cache is not None and now_mono < self._jwks_expires_at:
            return self._jwks_cache
        resp = await client.get(_GOOGLE_JWKS_URL)
        if resp.status_code != 200:
            raise OAuthUpstreamError("google_jwks_fetch_failed")
        payload = resp.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("keys"), list):
            raise OAuthUpstreamError("invalid_jwks_payload")
        self._jwks_cache = payload
        self._jwks_expires_at = now_mono + float(self._settings.oauth_jwks_cache_ttl_seconds)
        return payload

    async def exchange_and_verify(
        self,
        *,
        provider: OAuthProviderName,
        code: str,
        redirect_uri: str,
        code_verifier: str,
        expected_nonce: str,
    ) -> OAuthVerifiedProfile:
        """Exchange auth code over TLS without redirects and verify returned identity."""
        timeout = httpx.Timeout(self._settings.oauth_http_timeout_seconds)
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
                if provider == "google":
                    return await self._exchange_google(
                        client,
                        code=code,
                        redirect_uri=redirect_uri,
                        code_verifier=code_verifier,
                        expected_nonce=expected_nonce,
                    )
                return await self._exchange_facebook(
                    client,
                    code=code,
                    redirect_uri=redirect_uri,
                    code_verifier=code_verifier,
                )
        except OAuthUpstreamError:
            raise
        except httpx.HTTPError as exc:
            logger.warning(
                "oauth_upstream_http_error", provider=provider, error_type=type(exc).__name__
            )
            raise OAuthUpstreamError("upstream_network_error") from exc

    async def _exchange_google(
        self,
        client: httpx.AsyncClient,
        *,
        code: str,
        redirect_uri: str,
        code_verifier: str,
        expected_nonce: str,
    ) -> OAuthVerifiedProfile:
        client_id, client_secret = self._require_google_creds()
        token_resp = await client.post(
            _GOOGLE_TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "client_secret": client_secret,
                "code_verifier": code_verifier,
            },
        )
        if token_resp.status_code != 200:
            raise OAuthUpstreamError("google_token_exchange_failed")
        body = token_resp.json()
        id_token = body.get("id_token") if isinstance(body, dict) else None
        if not isinstance(id_token, str) or not id_token:
            raise OAuthUpstreamError("missing_id_token")

        jwks = await self._fetch_google_jwks(client, force_refresh=False)
        try:
            return verify_google_id_token(
                id_token=id_token,
                jwks_payload=jwks,
                client_id=client_id,
                expected_nonce=expected_nonce,
                leeway_seconds=self._settings.jwt_clock_skew_seconds,
            )
        except OAuthUpstreamError as first_err:
            if first_err.reason_code != "jwks_kid_not_found":
                raise
            refreshed_jwks = await self._fetch_google_jwks(client, force_refresh=True)
            return verify_google_id_token(
                id_token=id_token,
                jwks_payload=refreshed_jwks,
                client_id=client_id,
                expected_nonce=expected_nonce,
                leeway_seconds=self._settings.jwt_clock_skew_seconds,
            )

    async def _exchange_facebook(
        self,
        client: httpx.AsyncClient,
        *,
        code: str,
        redirect_uri: str,
        code_verifier: str,
    ) -> OAuthVerifiedProfile:
        app_id, app_secret = self._require_facebook_creds()
        token_resp = await client.post(
            _FACEBOOK_TOKEN_URL,
            data={
                "client_id": app_id,
                "client_secret": app_secret,
                "redirect_uri": redirect_uri,
                "code": code,
                "code_verifier": code_verifier,
            },
        )
        if token_resp.status_code != 200:
            raise OAuthUpstreamError("facebook_token_exchange_failed")
        token_data = token_resp.json()
        fb_access_token = token_data.get("access_token") if isinstance(token_data, dict) else None
        if not isinstance(fb_access_token, str) or not fb_access_token:
            raise OAuthUpstreamError("missing_facebook_access_token")

        proof = compute_facebook_appsecret_proof(
            access_token=fb_access_token,
            app_secret=app_secret,
        )
        me_resp = await client.get(
            _FACEBOOK_ME_URL,
            params={
                "fields": "id,name,email",
                "access_token": fb_access_token,
                "appsecret_proof": proof,
            },
        )
        if me_resp.status_code != 200:
            raise OAuthUpstreamError("facebook_graph_me_failed")
        me = me_resp.json()
        subject = str(me.get("id") or "").strip() if isinstance(me, dict) else ""
        if not subject:
            raise OAuthUpstreamError("missing_facebook_id")

        raw_email = me.get("email") if isinstance(me, dict) else None
        email = (
            raw_email.strip().lower() if isinstance(raw_email, str) and raw_email.strip() else None
        )
        raw_name = me.get("name") if isinstance(me, dict) else None
        display_name = (
            raw_name.strip()[:120] if isinstance(raw_name, str) and raw_name.strip() else None
        )
        # Facebook Graph email ownership is not cryptographically attested like OIDC email_verified.
        return OAuthVerifiedProfile(
            provider="facebook",
            subject=subject,
            email=email,
            email_verified=False,
            display_name=display_name,
        )
