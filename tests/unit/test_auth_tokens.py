# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Auth Tokens
"""Tests for HMAC-signed token creation and verification.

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

from fluctara.platform.auth import create_token, verify_token


def test_roundtrip() -> None:
    token = create_token("user123", "secret", ttl_s=3600)
    result = verify_token(token, "secret")
    assert result is not None
    assert result["user_id"] == "user123"


def test_expired_returns_none() -> None:
    token = create_token("user123", "secret", ttl_s=-1)
    assert verify_token(token, "secret") is None


def test_tampered_returns_none() -> None:
    token = create_token("user123", "secret", ttl_s=3600)
    tampered = token[:-4] + "XXXX"
    assert verify_token(tampered, "secret") is None


def test_wrong_secret_returns_none() -> None:
    token = create_token("user123", "secret", ttl_s=3600)
    assert verify_token(token, "other_secret") is None


def test_wrong_number_of_parts_returns_none() -> None:
    assert verify_token("no-dot-here", "secret") is None


def test_malformed_payload_passing_hmac_returns_none() -> None:
    # A payload that is not valid base64/JSON but carries a correct signature
    # passes the HMAC check and is rejected by the decode guard.
    secret = "secret"
    bad_payload = "!!!not-valid-base64!!!"
    sig = hmac.new(secret.encode(), bad_payload.encode(), hashlib.sha256).hexdigest()
    assert verify_token(f"{bad_payload}.{sig}", secret) is None


def _signed(payload: object, secret: str = "secret") -> str:
    raw = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = hmac.new(secret.encode(), raw.encode(), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def test_signed_payload_missing_or_wrong_claims_returns_none() -> None:
    # Valid base64/JSON with a correct signature but malformed claims must be
    # rejected (401), never raise a KeyError (500).
    now = int(time.time()) + 3600
    assert verify_token(_signed({"exp": now}), "secret") is None  # no sub
    assert verify_token(_signed({"sub": "u"}), "secret") is None  # no exp
    assert verify_token(_signed({"sub": 123, "exp": now}), "secret") is None  # sub not str
    assert verify_token(_signed({"sub": "u", "exp": "soon"}), "secret") is None  # exp not num
    assert verify_token(_signed(["not", "a", "dict"]), "secret") is None  # not an object


def test_expected_type_rejects_a_mismatched_token_type() -> None:
    # An ``mfa`` password-step challenge must not satisfy an ``access`` request
    # (token-type confusion), and vice versa.
    mfa = create_token("u", "secret", ttl_s=300, token_type="mfa")
    access = create_token("u", "secret", ttl_s=900, token_type="access")
    assert verify_token(mfa, "secret", expected_type="access") is None
    assert verify_token(access, "secret", expected_type="mfa") is None


def test_expected_type_accepts_the_matching_token_type() -> None:
    mfa = create_token("u", "secret", ttl_s=300, token_type="mfa")
    access = create_token("u", "secret", ttl_s=900, token_type="access")
    assert verify_token(mfa, "secret", expected_type="mfa") is not None
    assert verify_token(access, "secret", expected_type="access") is not None


def test_expected_type_none_leaves_the_type_unconstrained() -> None:
    # Backwards-compatible default: no ``expected_type`` accepts any valid typ.
    mfa = create_token("u", "secret", ttl_s=300, token_type="mfa")
    result = verify_token(mfa, "secret")
    assert result is not None
    assert result["typ"] == "mfa"


def test_expected_access_accepts_a_legacy_token_without_a_typ_claim() -> None:
    # A signed token carrying no ``typ`` reads as ``access`` (back-compat), so it
    # still satisfies an ``access`` request.
    legacy = _signed({"sub": "u", "exp": int(time.time()) + 3600})
    result = verify_token(legacy, "secret", expected_type="access")
    assert result is not None
    assert result["typ"] == "access"


def test_payload_needing_no_base64_padding() -> None:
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
