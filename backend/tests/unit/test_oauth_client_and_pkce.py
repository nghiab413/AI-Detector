"""Unit tests for Phase 4 OAuth PKCE, Google OIDC JWKS RS256, Facebook HMAC, & security guards."""

import base64
import hashlib
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm
from pydantic import SecretStr, ValidationError

from app.core.domain_errors import AppError
from app.services.oauth import sanitize_next_path
from app.services.oauth_client import (
    HttpOAuthProviderClient,
    OAuthUpstreamError,
    compute_facebook_appsecret_proof,
    generate_pkce_pair,
    verify_google_id_token,
)
from tests.conftest import make_test_settings


def _generate_rsa_jwk_pair(kid: str) -> tuple[rsa.RSAPrivateKey, dict[str, Any]]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk_dict = RSAAlgorithm.to_jwk(private_key.public_key(), as_dict=True)
    jwk_dict["kid"] = kid
    jwk_dict["use"] = "sig"
    jwk_dict["alg"] = "RS256"
    return private_key, jwk_dict


def _sign_google_jwt(
    private_key: rsa.RSAPrivateKey,
    *,
    kid: str,
    aud: str = "google-client-id",
    iss: str = "https://accounts.google.com",
    nonce: str = "nonce-123",
    sub: str = "google-sub-42",
    email: str | None = "Lecturer@Example.COM",
    email_verified: bool = True,
    exp_offset: int = 300,
    alg: str = "RS256",
) -> str:
    now = int(time.time())
    payload: dict[str, Any] = {
        "iss": iss,
        "aud": aud,
        "sub": sub,
        "iat": now,
        "exp": now + exp_offset,
        "nonce": nonce,
        "email_verified": email_verified,
        "name": "  TS. Minh Anh  ",
    }
    if email is not None:
        payload["email"] = email
    return jwt.encode(
        payload,
        private_key,
        algorithm=alg,
        headers={"kid": kid, "typ": "JWT"},
    )


def test_pkce_s256_pair_matches_rfc7636() -> None:
    """generate_pkce_pair creates high-entropy verifier and matching S256 challenge."""
    verifier, challenge = generate_pkce_pair()
    assert len(verifier) >= 43
    expected = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    assert challenge == expected
    assert "=" not in challenge


def test_facebook_appsecret_proof_deterministic_hmac() -> None:
    """Facebook appsecret_proof computes lowercase HMAC-SHA256 hex."""
    proof = compute_facebook_appsecret_proof(
        access_token="fb-access-token",
        app_secret="fb-app-secret-1234",
    )
    assert len(proof) == 64
    assert proof == compute_facebook_appsecret_proof(
        access_token="fb-access-token",
        app_secret="fb-app-secret-1234",
    )
    assert proof != compute_facebook_appsecret_proof(
        access_token="other-token",
        app_secret="fb-app-secret-1234",
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, "/dashboard"),
        ("", "/dashboard"),
        ("/settings?tab=linked", "/settings?tab=linked"),
        ("/analyses/123?tab=spans#top", "/analyses/123?tab=spans#top"),
    ],
)
def test_sanitize_next_path_accepts_safe_relative(raw: str | None, expected: str) -> None:
    """Safe internal paths pass validation unchanged."""
    assert sanitize_next_path(raw) == expected


@pytest.mark.parametrize(
    "malicious",
    [
        "https://evil.example/steal",
        "http://evil.example",
        "//evil.example/callback",
        "/\\evil.example",
        "javascript:alert(1)",
        "/javascript:alert(1)",
        "/dashboard\r\nSet-Cookie: a=b",
        "dashboard",
    ],
)
def test_sanitize_next_path_rejects_open_redirect(malicious: str) -> None:
    """External URLs, protocol-relative paths, schemes, and CRLFs fail closed with 400."""
    with pytest.raises(AppError) as exc_info:
        sanitize_next_path(malicious)
    assert exc_info.value.status_code == 400
    assert exc_info.value.code == "VALIDATION_ERROR"


def test_verify_google_id_token_valid_and_attack_cases() -> None:
    """Google OIDC verification checks RS256 signature, iss, aud, exp, nonce, & alg."""
    priv_1, jwk_1 = _generate_rsa_jwk_pair("kid-1")
    priv_wrong, _ = _generate_rsa_jwk_pair("kid-1")
    jwks = {"keys": [jwk_1]}

    token = _sign_google_jwt(priv_1, kid="kid-1")
    profile = verify_google_id_token(
        id_token=token,
        jwks_payload=jwks,
        client_id="google-client-id",
        expected_nonce="nonce-123",
    )
    assert profile.provider == "google"
    assert profile.subject == "google-sub-42"
    assert profile.email == "lecturer@example.com"
    assert profile.email_verified is True
    assert profile.display_name == "TS. Minh Anh"

    # Bad signature
    forged = _sign_google_jwt(priv_wrong, kid="kid-1")
    with pytest.raises(OAuthUpstreamError, match="invalid_id_token_signature"):
        verify_google_id_token(
            id_token=forged,
            jwks_payload=jwks,
            client_id="google-client-id",
            expected_nonce="nonce-123",
        )

    # Expired token
    expired = _sign_google_jwt(priv_1, kid="kid-1", exp_offset=-120)
    with pytest.raises(OAuthUpstreamError, match="invalid_id_token_signature"):
        verify_google_id_token(
            id_token=expired,
            jwks_payload=jwks,
            client_id="google-client-id",
            expected_nonce="nonce-123",
        )

    # Wrong aud
    wrong_aud = _sign_google_jwt(priv_1, kid="kid-1", aud="other-app")
    with pytest.raises(OAuthUpstreamError, match="invalid_id_token_signature"):
        verify_google_id_token(
            id_token=wrong_aud,
            jwks_payload=jwks,
            client_id="google-client-id",
            expected_nonce="nonce-123",
        )

    # Wrong iss
    wrong_iss = _sign_google_jwt(priv_1, kid="kid-1", iss="https://evil-idp.test")
    with pytest.raises(OAuthUpstreamError, match="invalid_id_token_signature"):
        verify_google_id_token(
            id_token=wrong_iss,
            jwks_payload=jwks,
            client_id="google-client-id",
            expected_nonce="nonce-123",
        )

    # Nonce mismatch (replay / substitution)
    wrong_nonce = _sign_google_jwt(priv_1, kid="kid-1", nonce="wrong-nonce")
    with pytest.raises(OAuthUpstreamError, match="invalid_id_token_nonce"):
        verify_google_id_token(
            id_token=wrong_nonce,
            jwks_payload=jwks,
            client_id="google-client-id",
            expected_nonce="nonce-123",
        )

    # alg=none rejection
    unsigned_none = jwt.encode(
        {
            "iss": "https://accounts.google.com",
            "aud": "google-client-id",
            "sub": "123",
            "exp": int(time.time()) + 300,
            "nonce": "nonce-123",
        },
        key="",
        algorithm="none",
        headers={"kid": "kid-1"},
    )
    with pytest.raises(OAuthUpstreamError, match="invalid_id_token_alg"):
        verify_google_id_token(
            id_token=unsigned_none,
            jwks_payload=jwks,
            client_id="google-client-id",
            expected_nonce="nonce-123",
        )


@pytest.mark.asyncio
async def test_http_oauth_client_authorize_jwks_rotation_and_fb_proof(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """HttpOAuthProviderClient sends PKCE S256, refreshes JWKS on kid miss, & signs FB proof."""
    cfg = make_test_settings(
        oauth_google_client_id="gid-1",
        oauth_google_client_secret=SecretStr("test-google-aaaaaaaa"),
        oauth_facebook_app_id="fbid-1",
        oauth_facebook_app_secret=SecretStr("test-fb-aaaaaaaaaaaa"),
    )
    client = HttpOAuthProviderClient(cfg)

    google_url = client.build_authorize_url(
        provider="google",
        redirect_uri="https://localhost/api/v1/auth/oauth/google/callback",
        state="state-xyz",
        nonce="nonce-abc",
        code_challenge="challenge-123",
    )
    g_qs = parse_qs(urlparse(google_url).query)
    assert g_qs["code_challenge_method"] == ["S256"]
    assert g_qs["code_challenge"] == ["challenge-123"]
    assert g_qs["nonce"] == ["nonce-abc"]
    assert "client_secret" not in google_url

    priv_old, jwk_old = _generate_rsa_jwk_pair("kid-old")
    priv_new, jwk_new = _generate_rsa_jwk_pair("kid-new")
    rotated_token = _sign_google_jwt(
        priv_new, kid="kid-new", aud="gid-1", nonce="nonce-abc", email="g@uni.edu"
    )
    jwks_calls = 0

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal jwks_calls
        if str(request.url).startswith("https://oauth2.googleapis.com/token"):
            return httpx.Response(200, json={"id_token": rotated_token})
        if str(request.url).startswith("https://www.googleapis.com/oauth2/v3/certs"):
            jwks_calls += 1
            if jwks_calls == 1:
                return httpx.Response(200, json={"keys": [jwk_old]})
            return httpx.Response(200, json={"keys": [jwk_old, jwk_new]})
        if str(request.url).startswith("https://graph.facebook.com/v21.0/oauth/access_token"):
            return httpx.Response(200, json={"access_token": "fb-tok-99"})
        if str(request.url).startswith("https://graph.facebook.com/v21.0/me"):
            expected_proof = compute_facebook_appsecret_proof(
                access_token="fb-tok-99", app_secret="test-fb-aaaaaaaaaaaa"
            )
            assert request.url.params.get("appsecret_proof") == expected_proof
            return httpx.Response(
                200,
                json={"id": "fb-uid-1", "name": "FB User", "email": "fb@example.com"},
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(_mock_handler)
    orig_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: orig_async_client(transport=transport, **kwargs),
    )

    # Suppress unused variable lint for priv_old
    assert priv_old.key_size == 2048

    g_profile = await client.exchange_and_verify(
        provider="google",
        code="g-code",
        redirect_uri="https://localhost/api/v1/auth/oauth/google/callback",
        code_verifier="verifier-1",
        expected_nonce="nonce-abc",
    )
    assert jwks_calls == 2  # First hit kid-old, second refreshed kid-new!
    assert g_profile.email == "g@uni.edu"
    assert g_profile.email_verified is True

    fb_profile = await client.exchange_and_verify(
        provider="facebook",
        code="fb-code",
        redirect_uri="https://localhost/api/v1/auth/oauth/facebook/callback",
        code_verifier="verifier-2",
        expected_nonce="",
    )
    assert fb_profile.provider == "facebook"
    assert fb_profile.subject == "fb-uid-1"
    assert fb_profile.email == "fb@example.com"
    assert fb_profile.email_verified is False


def test_oauth_secrets_redaction_and_prod_guard() -> None:
    """Configured OAuth secrets appear in secret_values() and prod rejects unconfigured."""
    cfg = make_test_settings(
        oauth_google_client_id="gid",
        oauth_google_client_secret=SecretStr("super-secret-google-oauth-key"),
        oauth_facebook_app_id="fbid",
        oauth_facebook_app_secret=SecretStr("super-secret-facebook-oauth-key"),
    )
    secrets_tuple = cfg.secret_values()
    assert "super-secret-google-oauth-key" in secrets_tuple
    assert "super-secret-facebook-oauth-key" in secrets_tuple
    assert "super-secret-google-oauth-key" not in f"{cfg!r}"

    with pytest.raises(ValidationError, match="oauth_google_client_secret"):
        make_test_settings(
            app_env="prod",
            oauth_google_client_id="gid",
            oauth_google_client_secret=SecretStr("dev-oauth-google-unconfigured"),
        )
