# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stream tokens tests
"""Tests for short-lived signed audio-stream tokens."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import NotRequired, TypedDict, Unpack

import pytest

from fluctara.platform.stream_tokens import (
    STREAM_TOKEN_HKDF_INFO,
    STREAM_TOKEN_HKDF_SALT,
    RetiredStreamToken,
    create_stream_token,
    stream_token_hmac_key,
    verify_stream_token,
)

_SECRET = "stream-secret-xyz"


class _TokenFields(TypedDict, total=False):
    """Claims a test replaces on the default token, typed as the issuer takes them."""

    protocol_id: str
    duration_s: float | None
    sample_rate: int
    bit_depth: int
    amplitude_scale: float
    ttl_s: int
    user_id: str | None
    admission_id: str | None


class _Token(TypedDict):
    """Every claim the issuer receives for one token."""

    protocol_id: str
    duration_s: float | None
    sample_rate: int
    bit_depth: int
    amplitude_scale: float
    ttl_s: int
    user_id: NotRequired[str | None]
    admission_id: NotRequired[str | None]


def _make(secret: str = _SECRET, **overrides: Unpack[_TokenFields]) -> str:
    params: _Token = {
        "protocol_id": "deep_sleep_induction",
        "duration_s": 300.0,
        "sample_rate": 44100,
        "bit_depth": 16,
        "amplitude_scale": 1.0,
        "ttl_s": 3600,
        **overrides,
    }
    return create_stream_token(secret, **params)


def _sign(payload: dict[str, object], secret: str = _SECRET) -> str:
    payload_b64 = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = hmac.new(stream_token_hmac_key(secret), payload_b64.encode(), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{sig}"


def _sign_raw(payload: dict[str, object], secret: str = _SECRET) -> str:
    """Sign the way tokens were signed before HKDF, with the secret itself."""
    payload_b64 = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = hmac.new(secret.encode(), payload_b64.encode(), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{sig}"


class TestRoundtrip:
    def test_valid_token_returns_render_params(self) -> None:
        claims = verify_stream_token(_make(), _SECRET)
        assert claims is not None
        assert claims["protocol_id"] == "deep_sleep_induction"
        assert claims["duration_s"] == 300.0
        assert claims["sample_rate"] == 44100
        assert claims["bit_depth"] == 16
        assert claims["amplitude_scale"] == 1.0
        assert claims["exp"] > time.time()

    def test_none_duration_round_trips_as_none(self) -> None:
        claims = verify_stream_token(_make(duration_s=None), _SECRET)
        assert claims is not None
        assert claims["duration_s"] is None

    def test_user_and_admission_round_trip_including_exact_base64_block(self) -> None:
        """Signed tokens with user/admission claims and 4-byte-aligned payloads verify."""
        token = _make(user_id="user-42", admission_id="adm-99")
        claims = verify_stream_token(token, _SECRET)
        assert claims is not None
        assert claims["user_id"] == "user-42"
        assert claims["admission_id"] == "adm-99"

        # Exercise every base64url length mod 4, including padding == 4 (no '=' needed).
        for pad_len in range(4):
            aligned = _make(protocol_id="p" * (1 + pad_len), user_id="u1", admission_id=None)
            verified = verify_stream_token(aligned, _SECRET)
            assert verified is not None
            assert verified["user_id"] == "u1"
            assert verified["admission_id"] is None


class TestRejection:
    def test_expired_token_is_rejected(self) -> None:
        assert verify_stream_token(_make(ttl_s=-1), _SECRET) is None

    def test_wrong_secret_is_rejected(self) -> None:
        assert verify_stream_token(_make(), "other-secret") is None

    def test_tampered_signature_is_rejected(self) -> None:
        token = _make()
        body, _sig = token.split(".")
        assert verify_stream_token(f"{body}.deadbeef", _SECRET) is None

    def test_malformed_token_is_rejected(self) -> None:
        assert verify_stream_token("no-dot-here", _SECRET) is None
        assert verify_stream_token("too.many.parts", _SECRET) is None

    def test_non_json_payload_is_rejected(self) -> None:
        payload_b64 = base64.urlsafe_b64encode(b"not-json").decode().rstrip("=")
        sig = hmac.new(
            stream_token_hmac_key(_SECRET), payload_b64.encode(), hashlib.sha256
        ).hexdigest()
        assert verify_stream_token(f"{payload_b64}.{sig}", _SECRET) is None

    def test_missing_field_is_rejected(self) -> None:
        token = _sign({"dur": 1.0, "sr": 44100, "bd": 16, "amp": 1.0, "exp": int(time.time()) + 60})
        assert verify_stream_token(token, _SECRET) is None

    @pytest.mark.parametrize("body", [5, "a-string", [1, 2, 3], None])
    def test_signed_non_object_payload_is_rejected(self, body: object) -> None:
        """A validly signed payload that is not a JSON object returns None.

        Without the isinstance guard, ``payload.get("exp")`` on a bare int, str,
        list or null would raise AttributeError (a 500) instead of a clean
        rejection — matching the defence in ``auth.verify_token``.
        """
        payload_b64 = base64.urlsafe_b64encode(json.dumps(body).encode()).decode().rstrip("=")
        sig = hmac.new(
            stream_token_hmac_key(_SECRET), payload_b64.encode(), hashlib.sha256
        ).hexdigest()
        assert verify_stream_token(f"{payload_b64}.{sig}", _SECRET) is None

    def test_non_numeric_field_is_rejected(self) -> None:
        token = _sign(
            {
                "pid": "x",
                "dur": "abc",
                "sr": 44100,
                "bd": 16,
                "amp": 1.0,
                "exp": int(time.time()) + 60,
            }
        )
        assert verify_stream_token(token, _SECRET) is None

    @pytest.mark.parametrize(
        "extra",
        [
            {"uid": ""},
            {"uid": 123},
            {"uid": "user-1", "admission": ""},
            {"uid": "user-1", "admission": 456},
        ],
    )
    def test_invalid_uid_or_admission_is_rejected(self, extra: dict[str, object]) -> None:
        """Empty or non-string uid and admission claims are rejected cleanly."""
        token = _sign(
            {
                "pid": "x",
                "dur": 10.0,
                "sr": 44100,
                "bd": 16,
                "amp": 1.0,
                "exp": int(time.time()) + 60,
                **extra,
            }
        )
        assert verify_stream_token(token, _SECRET) is None

    def test_raw_secret_derivation_is_refused(self) -> None:
        """A token HMAC'd with the raw secret, the previous derivation, is refused."""
        assert STREAM_TOKEN_HKDF_INFO == b"fluctara-stream-token-hmac-v1"
        payload = {
            "pid": "deep_sleep_induction",
            "dur": 300.0,
            "sr": 44100,
            "bd": 16,
            "amp": 1.0,
            "exp": int(time.time()) + 3600,
        }
        token = _sign_raw(payload)
        with pytest.raises(RetiredStreamToken, match="previous key"):
            verify_stream_token(token, _SECRET)
        current = _sign(payload)
        assert current != token
        claims = verify_stream_token(current, _SECRET)
        assert claims is not None
        assert claims["protocol_id"] == "deep_sleep_induction"

    def test_hkdf_salt_and_info_have_a_known_answer(self) -> None:
        """The salt and info are pinned: a fixed secret derives one fixed key."""
        assert STREAM_TOKEN_HKDF_INFO == b"fluctara-stream-token-hmac-v1"
        assert STREAM_TOKEN_HKDF_SALT == b"fluctara-stream-token-hkdf-salt-v1"
        derived = stream_token_hmac_key(_SECRET)
        assert derived.hex() == ("ab2c2d39f785a9efe47e3e06db6158419ad1718ded1fbbc492273401ef0405b7")
        prk = hmac.new(STREAM_TOKEN_HKDF_SALT, _SECRET.encode(), hashlib.sha256).digest()
        answer = hmac.new(prk, STREAM_TOKEN_HKDF_INFO + b"\x01", hashlib.sha256).digest()
        assert derived == answer


@pytest.mark.parametrize(
    "signature",
    [
        "é",
        "abcd",
        "A" * 64,
        "g" * 64,
    ],
)
def test_a_signature_that_is_not_64_lowercase_hex_is_invalid(signature: str) -> None:
    """Non-ASCII, the wrong length, and uppercase hex are refused before comparison."""
    assert verify_stream_token(f"abc.{signature}", _SECRET) is None


@pytest.mark.parametrize("bit_depth", [16, 24, 32])
def test_bit_depth_preserved(bit_depth: int) -> None:
    claims = verify_stream_token(_make(bit_depth=bit_depth), _SECRET)
    assert claims is not None
    assert claims["bit_depth"] == bit_depth
