# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test asymmetric token signing
"""Unit pins for Ed25519 token format, key selection, and configuration."""

from __future__ import annotations

import base64
import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from fluctara.platform.token_signing import (
    TokenSigningConfigurationError,
    TokenSigningSettings,
    load_token_signing_settings,
    sign_payload,
    validate_token_signing_configuration,
    verify_payload,
)


def _encoded(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _key_pair() -> tuple[str, str]:
    private = Ed25519PrivateKey.generate()
    return _encoded(private.private_bytes_raw()), _encoded(private.public_key().public_bytes_raw())


def _configure(
    monkeypatch: pytest.MonkeyPatch,
    *,
    kid: str = "auth-2026-07",
) -> tuple[str, str]:
    private, public = _key_pair()
    monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY", private)
    monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_KID", kid)
    return private, public


def _manually_signed_payload(settings: TokenSigningSettings, payload_json: str) -> str:
    """Sign exact payload JSON through the production Ed25519 key material."""
    assert settings.private_key is not None
    assert settings.active_kid is not None
    header = _encoded(
        json.dumps(
            {
                "alg": "EdDSA",
                "kid": settings.active_kid,
                "typ": "FLUCTARA",
                "v": 2,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    )
    payload = _encoded(payload_json.encode())
    signature = _encoded(settings.private_key.sign(f"{header}.{payload}".encode()))
    return f"{header}.{payload}.{signature}"


def test_sign_and_verify_roundtrip_has_protected_kid(monkeypatch: pytest.MonkeyPatch) -> None:
    _configure(monkeypatch)
    settings = load_token_signing_settings()

    token = sign_payload({"sub": "user-1", "exp": 2_000_000_000}, settings)
    header_raw, _, _ = token.split(".")
    header = json.loads(base64.urlsafe_b64decode(header_raw + "=" * (-len(header_raw) % 4)))

    assert header == {"alg": "EdDSA", "kid": "auth-2026-07", "typ": "FLUCTARA", "v": 2}
    assert verify_payload(token, settings) == {"sub": "user-1", "exp": 2_000_000_000}


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_correctly_signed_non_finite_payload_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
    constant: str,
) -> None:
    _configure(monkeypatch)
    settings = load_token_signing_settings()
    token = _manually_signed_payload(
        settings,
        f'{{"exp":{constant},"sub":"victim","typ":"access"}}',
    )

    assert verify_payload(token, settings) is None


@pytest.mark.parametrize("part", [0, 1, 2])
def test_tampering_any_compact_part_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
    part: int,
) -> None:
    _configure(monkeypatch)
    settings = load_token_signing_settings()
    pieces = sign_payload({"sub": "user-1", "exp": 2_000_000_000}, settings).split(".")
    pieces[part] = ("A" if pieces[part][0] != "A" else "B") + pieces[part][1:]

    assert verify_payload(".".join(pieces), settings) is None


def test_rotation_keeps_retired_public_key_for_verification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old_private, old_public = _configure(monkeypatch, kid="old")
    old_settings = load_token_signing_settings()
    old_token = sign_payload({"sub": "user-1", "exp": 2_000_000_000}, old_settings)

    new_private, _ = _key_pair()
    monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY", new_private)
    monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_KID", "new")
    monkeypatch.setenv("FLUCTARA_TOKEN_VERIFY_KEYS", json.dumps({"old": old_public}))
    rotated = load_token_signing_settings()

    assert old_private != new_private
    assert verify_payload(old_token, rotated) == {"sub": "user-1", "exp": 2_000_000_000}


def test_verification_only_adapter_needs_no_private_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, public = _configure(monkeypatch, kid="issuer")
    issuer = load_token_signing_settings()
    token = sign_payload({"sub": "user-1", "exp": 2_000_000_000}, issuer)

    monkeypatch.delenv("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY")
    monkeypatch.delenv("FLUCTARA_TOKEN_SIGNING_KID")
    monkeypatch.setenv("FLUCTARA_TOKEN_VERIFY_KEYS", json.dumps({"issuer": public}))
    verifier = load_token_signing_settings()

    assert verifier.signing_enabled is False
    assert verify_payload(token, verifier) == {"sub": "user-1", "exp": 2_000_000_000}


def test_unknown_kid_is_rejected_even_with_a_valid_signature(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure(monkeypatch, kid="removed")
    old_settings = load_token_signing_settings()
    token = sign_payload({"sub": "user-1", "exp": 2_000_000_000}, old_settings)

    _configure(monkeypatch, kid="current")
    current_settings = load_token_signing_settings()

    assert verify_payload(token, current_settings) is None


def test_configured_active_public_key_must_match_private_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure(monkeypatch, kid="active")
    _, wrong_public = _key_pair()
    monkeypatch.setenv("FLUCTARA_TOKEN_VERIFY_KEYS", json.dumps({"active": wrong_public}))

    with pytest.raises(TokenSigningConfigurationError, match="does not match"):
        load_token_signing_settings()


def test_configured_active_public_key_may_match_private_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, public = _configure(monkeypatch, kid="active")
    monkeypatch.setenv("FLUCTARA_TOKEN_VERIFY_KEYS", json.dumps({"active": public}))
    settings = load_token_signing_settings()
    token = sign_payload({"sub": "user-1", "exp": 2_000_000_000}, settings)

    assert verify_payload(token, settings) == {"sub": "user-1", "exp": 2_000_000_000}


@pytest.mark.parametrize(
    ("name", "value", "match"),
    [
        ("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY", "not-base64!", "base64"),
        ("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY", "é", "non-empty"),
        ("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY", "", "requires"),
        ("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY", "AA==", "unpadded"),
        ("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY", "AA", "32 bytes"),
        ("FLUCTARA_TOKEN_SIGNING_KID", "spaces are forbidden", "1-64 ASCII"),
        ("FLUCTARA_TOKEN_VERIFY_KEYS", "[]", "JSON object"),
        ("FLUCTARA_TOKEN_VERIFY_KEYS", '{"old":7}', "base64 string"),
        ("FLUCTARA_TOKEN_VERIFY_KEYS", '{"old":"AA"}', "32 bytes"),
        ("FLUCTARA_TOKEN_VERIFY_KEYS", '{"old":"AA","old":"AA"}', "duplicate"),
    ],
)
def test_malformed_key_configuration_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    value: str,
    match: str,
) -> None:
    _configure(monkeypatch)
    monkeypatch.setenv(name, value)

    with pytest.raises(TokenSigningConfigurationError, match=match):
        load_token_signing_settings()


def test_kid_without_private_key_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY", raising=False)
    monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_KID", "orphan")

    with pytest.raises(TokenSigningConfigurationError, match="requires"):
        load_token_signing_settings()


def test_noncanonical_private_key_base64_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    private, _ = _key_pair()
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    last_index = alphabet.index(private[-1])
    assert last_index % 4 == 0
    noncanonical = private[:-1] + alphabet[last_index + 1]
    monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY", noncanonical)
    monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_KID", "active")

    with pytest.raises(TokenSigningConfigurationError, match="canonical"):
        load_token_signing_settings()


def test_service_cannot_disable_legacy_before_enabling_ed25519(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY", raising=False)
    monkeypatch.delenv("FLUCTARA_TOKEN_SIGNING_KID", raising=False)
    monkeypatch.setenv("FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC", "false")

    with pytest.raises(TokenSigningConfigurationError, match="requires an active"):
        validate_token_signing_configuration()


def test_noncanonical_and_oversized_compact_values_are_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure(monkeypatch)
    settings = load_token_signing_settings()
    token = sign_payload({"sub": "user-1", "exp": 2_000_000_000}, settings)
    header, payload, signature = token.split(".")

    assert verify_payload(f"{header}=.{payload}.{signature}", settings) is None
    assert verify_payload(f"{'A' * 513}.{payload}.{signature}", settings) is None
    assert verify_payload(f"{header}.{'A' * 4097}.{signature}", settings) is None
    assert verify_payload(f"{header}.{payload}.{'A' * 129}", settings) is None


def test_signed_header_with_invalid_kid_type_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure(monkeypatch)
    settings = load_token_signing_settings()
    assert settings.private_key is not None
    header = _encoded(
        json.dumps(
            {"alg": "EdDSA", "kid": 7, "typ": "FLUCTARA", "v": 2},
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    )
    payload = _encoded(json.dumps({"sub": "user-1"}).encode())
    signature = _encoded(settings.private_key.sign(f"{header}.{payload}".encode()))

    assert verify_payload(f"{header}.{payload}.{signature}", settings) is None


def test_sign_payload_requires_active_key_and_verify_rejects_wrong_part_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Signing fails closed without an active key and verification rejects non-3-part tokens."""
    monkeypatch.delenv("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY", raising=False)
    monkeypatch.delenv("FLUCTARA_TOKEN_SIGNING_KID", raising=False)
    monkeypatch.delenv("FLUCTARA_TOKEN_VERIFY_KEYS", raising=False)
    disabled = load_token_signing_settings()

    with pytest.raises(TokenSigningConfigurationError, match="no active Ed25519 signing key"):
        sign_payload({"sub": "user-1"}, disabled)

    assert verify_payload("two.parts", disabled) is None
    assert verify_payload("one.two.three.four", disabled) is None
