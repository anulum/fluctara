# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Auth Tokens
"""Tests for auth token creation and verification during Ed25519 migration.

Covers the create/verify round-trip, expiry rejection, signature tampering,
wrong-secret rejection, the malformed-parts guard, and a payload that passes
the HMAC check but fails base64/JSON decoding.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from fluctara.platform.auth import (
    create_token,
    hash_refresh,
    new_csrf_token,
    new_refresh_token,
    verify_token,
)
from fluctara.platform.token_signing import load_token_signing_settings, sign_payload


def _enable_ed25519(monkeypatch: pytest.MonkeyPatch, *, kid: str = "active") -> str:
    """Configure an ephemeral Ed25519 signing key in the test environment."""
    private = Ed25519PrivateKey.generate()
    encoded = base64.urlsafe_b64encode(private.private_bytes_raw()).decode().rstrip("=")
    monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY", encoded)
    monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_KID", kid)
    return encoded


def test_roundtrip() -> None:
    """Minting and verifying tokens round-trips subject, optional jti, and opaque tokens."""
    token = create_token("user123", "secret", ttl_s=3600)
    result = verify_token(token, "secret")
    assert result is not None
    assert result["user_id"] == "user123"
    assert "jti" not in result

    token_with_jti = create_token("user123", "secret", ttl_s=3600, jti="jti-roundtrip-1")
    result_with_jti = verify_token(token_with_jti, "secret")
    assert result_with_jti is not None
    assert result_with_jti["jti"] == "jti-roundtrip-1"

    refresh_a = new_refresh_token()
    refresh_b = new_refresh_token()
    assert len(refresh_a) >= 32
    assert refresh_a != refresh_b
    assert len(hash_refresh(refresh_a)) == 64
    assert hash_refresh(refresh_a) == hash_refresh(refresh_a)

    csrf_a = new_csrf_token()
    csrf_b = new_csrf_token()
    assert len(csrf_a) >= 24
    assert csrf_a != csrf_b


def test_expired_returns_none() -> None:
    """Expired tokens are rejected and return None."""
    token = create_token("user123", "secret", ttl_s=-1)
    assert verify_token(token, "secret") is None


def test_tampered_returns_none() -> None:
    """A token with a modified signature is rejected."""
    token = create_token("user123", "secret", ttl_s=3600)
    tampered = token[:-4] + "XXXX"
    assert verify_token(tampered, "secret") is None


def test_wrong_secret_returns_none() -> None:
    """Verification fails when given a different HMAC secret."""
    token = create_token("user123", "secret", ttl_s=3600)
    assert verify_token(token, "other_secret") is None


def test_wrong_number_of_parts_returns_none() -> None:
    """Tokens lacking dot-delimited segments are rejected."""
    assert verify_token("no-dot-here", "secret") is None


def test_malformed_payload_passing_hmac_returns_none() -> None:
    """A validly signed payload with corrupt base64 or JSON fails closed."""
    # A payload that is not valid base64/JSON but carries a correct signature
    # passes the HMAC check and is rejected by the decode guard.
    secret = "secret"
    bad_payload = "!!!not-valid-base64!!!"
    sig = hmac.new(secret.encode(), bad_payload.encode(), hashlib.sha256).hexdigest()
    assert verify_token(f"{bad_payload}.{sig}", secret) is None


def _signed(payload: object, secret: str = "secret") -> str:
    """Sign an arbitrary JSON payload using the legacy two-part HMAC token format."""
    raw = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = hmac.new(secret.encode(), raw.encode(), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def test_signed_payload_missing_or_wrong_claims_returns_none() -> None:
    """Signed payloads with missing or invalid claim types fail closed without raising."""
    # Valid base64/JSON with a correct signature but malformed claims must be
    # rejected (401), never raise a KeyError (500).
    now = int(time.time()) + 3600
    assert verify_token(_signed({"exp": now}), "secret") is None  # no sub
    assert verify_token(_signed({"sub": "u"}), "secret") is None  # no exp
    assert verify_token(_signed({"sub": 123, "exp": now}), "secret") is None  # sub not str
    assert verify_token(_signed({"sub": "u", "exp": "soon"}), "secret") is None  # exp not num
    assert verify_token(_signed(["not", "a", "dict"]), "secret") is None  # not an object
    assert verify_token(_signed({"sub": "u", "exp": now, "jti": ""}), "secret") is None
    assert verify_token(_signed({"sub": "u", "exp": now, "jti": "   "}), "secret") is None
    assert verify_token(_signed({"sub": "u", "exp": now, "jti": 99}), "secret") is None


@pytest.mark.parametrize("expiry", [float("nan"), float("inf"), float("-inf"), True])
def test_legacy_signed_non_finite_or_boolean_expiry_is_rejected(expiry: float | bool) -> None:
    """Legacy HMAC tokens carrying non-finite or boolean expiry claims are rejected."""
    token = _signed({"sub": "victim", "exp": expiry, "typ": "access"})

    assert verify_token(token, "secret", expected_type="access") is None


def test_expected_type_rejects_a_mismatched_token_type() -> None:
    """Verification refuses tokens whose purpose claim mismatches expected_type."""
    # An ``mfa`` password-step challenge must not satisfy an ``access`` request
    # (token-type confusion), and vice versa.
    mfa = create_token("u", "secret", ttl_s=300, token_type="mfa")
    access = create_token("u", "secret", ttl_s=900, token_type="access")
    assert verify_token(mfa, "secret", expected_type="access") is None
    assert verify_token(access, "secret", expected_type="mfa") is None


def test_expected_type_accepts_the_matching_token_type() -> None:
    """Verification accepts tokens whose purpose claim matches expected_type."""
    mfa = create_token("u", "secret", ttl_s=300, token_type="mfa")
    access = create_token("u", "secret", ttl_s=900, token_type="access")
    assert verify_token(mfa, "secret", expected_type="mfa") is not None
    assert verify_token(access, "secret", expected_type="access") is not None


def test_expected_type_none_leaves_the_type_unconstrained() -> None:
    """Omitting expected_type accepts any valid signed purpose claim."""
    # Backwards-compatible default: no ``expected_type`` accepts any valid typ.
    mfa = create_token("u", "secret", ttl_s=300, token_type="mfa")
    result = verify_token(mfa, "secret")
    assert result is not None
    assert result["typ"] == "mfa"


def test_expected_access_accepts_a_legacy_token_without_a_typ_claim() -> None:
    """Legacy HMAC tokens lacking a typ claim default to access."""
    # A signed token carrying no ``typ`` reads as ``access`` (back-compat), so it
    # still satisfies an ``access`` request.
    legacy = _signed({"sub": "u", "exp": int(time.time()) + 3600})
    result = verify_token(legacy, "secret", expected_type="access")
    assert result is not None
    assert result["typ"] == "access"


def test_payload_needing_no_base64_padding() -> None:
    """Legacy payloads already aligned to a 4-byte base64 boundary decode cleanly."""
    # Exercise the no-padding branch: build a token whose base64 payload length
    # is already a multiple of four, so verify_token skips padding restoration.
    secret = "secret"
    payload_b64 = ""
    for filler in ("u", "us", "use", "user"):
        raw = json.dumps({"sub": filler, "exp": int(time.time()) + 3600}).encode()
        candidate = base64.urlsafe_b64encode(raw).decode().rstrip("=")
        if len(candidate) % 4 == 0:
            payload_b64 = candidate
            break
    assert payload_b64, "no unpadded payload found"
    sig = hmac.new(secret.encode(), payload_b64.encode(), hashlib.sha256).hexdigest()
    result = verify_token(f"{payload_b64}.{sig}", secret)
    assert result is not None
    assert result["user_id"] in ("u", "us", "use", "user")


def test_ed25519_roundtrip_uses_three_parts_and_ignores_hmac_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ed25519 tokens use three segments and verify independently of HMAC secrets."""
    _enable_ed25519(monkeypatch)
    token = create_token("asymmetric-user", "mint-side-hmac-secret")

    assert len(token.split(".")) == 3
    result = verify_token(token, "different-verifier-hmac-secret", expected_type="access")
    assert result is not None
    assert result["user_id"] == "asymmetric-user"


@pytest.mark.parametrize("token_type", [None, 7, True])
def test_ed25519_v2_requires_an_explicit_string_type(
    monkeypatch: pytest.MonkeyPatch,
    token_type: object,
) -> None:
    """Ed25519 tokens without an explicit string typ claim are rejected."""
    _enable_ed25519(monkeypatch)
    payload: dict[str, object] = {"sub": "victim", "exp": int(time.time()) + 3600}
    if token_type is not None:
        payload["typ"] = token_type
    token = sign_payload(payload, load_token_signing_settings())

    assert verify_token(token, "unused", expected_type="access") is None


def test_legacy_hmac_token_is_accepted_during_ed25519_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Legacy HMAC tokens remain accepted during the active Ed25519 migration window."""
    _enable_ed25519(monkeypatch)
    legacy = _signed({"sub": "legacy-user", "exp": int(time.time()) + 3600})

    assert verify_token(legacy, "secret", expected_type="access") is not None


def test_legacy_hmac_token_is_rejected_after_window_closes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Legacy HMAC tokens are refused once legacy acceptance is disabled."""
    _enable_ed25519(monkeypatch)
    monkeypatch.setenv("FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC", "false")
    legacy = _signed({"sub": "legacy-user", "exp": int(time.time()) + 3600})

    assert verify_token(legacy, "secret", expected_type="access") is None


def test_header_algorithm_cannot_redirect_into_hmac_verification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A forged HS256 header on a three-part token is rejected rather than downgraded."""
    encoded_private = _enable_ed25519(monkeypatch)
    token = create_token("user", "secret")
    header_b64, payload_b64, _ = token.split(".")
    header = json.loads(base64.urlsafe_b64decode(header_b64 + "=" * (-len(header_b64) % 4)))
    header["alg"] = "HS256"
    forged_header = (
        base64.urlsafe_b64encode(json.dumps(header, sort_keys=True, separators=(",", ":")).encode())
        .decode()
        .rstrip("=")
    )
    private = Ed25519PrivateKey.from_private_bytes(
        base64.urlsafe_b64decode(encoded_private + "=" * (-len(encoded_private) % 4))
    )
    signing_input = f"{forged_header}.{payload_b64}".encode()
    valid_ed_signature = base64.urlsafe_b64encode(private.sign(signing_input)).decode().rstrip("=")

    assert verify_token(f"{forged_header}.{payload_b64}.{valid_ed_signature}", "secret") is None


def test_create_token_refuses_an_oversized_ed25519_subject(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Oversized Ed25519 subjects raise ValueError instead of emitting huge tokens."""
    _enable_ed25519(monkeypatch)

    with pytest.raises(ValueError, match="exceeds"):
        create_token("x" * 4096, "secret")


def test_create_token_rejects_negative_security_epoch() -> None:
    """Minting a token with a negative security_epoch or blank jti raises ValueError."""
    with pytest.raises(ValueError, match="security_epoch must not be negative"):
        create_token("user-1", "secret", security_epoch=-1)
    with pytest.raises(ValueError, match="jti must be a non-empty string"):
        create_token("user-1", "secret", jti="")
    with pytest.raises(ValueError, match="jti must be a non-empty string"):
        create_token("user-1", "secret", jti="   ")


@pytest.mark.parametrize("bad_epoch", [True, False, "0", -1])
def test_verify_token_rejects_invalid_epoch_claim(bad_epoch: object) -> None:
    """Signed tokens carrying boolean, non-integer, or negative epochs are rejected."""
    token = _signed({"sub": "user-1", "exp": int(time.time()) + 3600, "epoch": bad_epoch})
    assert verify_token(token, "secret") is None
