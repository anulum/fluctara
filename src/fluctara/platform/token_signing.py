# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Asymmetric token signing
"""Ed25519 token signing with explicit key identifiers and rotation support.

The compact token is deliberately small and JWT-like, but it is a Fluctara
protocol rather than a general JWT implementation. Its protected header is
fixed to Ed25519 (``EdDSA``), version 2, and an exact ``kid``. Verifiers select
only a configured Ed25519 public key; no header value can redirect a token into
the legacy HMAC verifier.

Key material is raw Ed25519 bytes encoded as unpadded URL-safe base64:

* ``FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY`` — 32-byte private seed.
* ``FLUCTARA_TOKEN_SIGNING_KID`` — identifier for newly minted tokens.
* ``FLUCTARA_TOKEN_VERIFY_KEYS`` — optional JSON object of ``kid`` to 32-byte
  public key, including retired signing keys during a rotation window.
* ``FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC`` — accept old two-part tokens (default
  ``true`` for the initial migration window).

When an active private key is configured, its derived public key is always
installed under the active ``kid``. A conflicting configured public key fails
closed instead of creating tokens the same process cannot verify.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from types import MappingProxyType
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from fluctara.config import (
    token_accept_legacy_hmac,
    token_signing_kid,
    token_signing_private_key,
    token_verify_keys,
)

_HEADER = {"alg": "EdDSA", "typ": "FLUCTARA", "v": 2}
_HEADER_KEYS = frozenset((*_HEADER, "kid"))
_KID_RE = re.compile(r"[A-Za-z0-9._-]{1,64}\Z")
_MAX_HEADER_B64 = 512
_MAX_PAYLOAD_B64 = 4096
_MAX_SIGNATURE_B64 = 128


class TokenSigningConfigurationError(RuntimeError):
    """The configured signing or verification key set is unusable."""


@dataclass(frozen=True)
class TokenSigningSettings:
    """Parsed key material for one signing or verification operation.

    Attributes
    ----------
    private_key : (Ed25519PrivateKey | None)
        Active private key, or ``None`` on a legacy or verify-only node.
    active_kid : str | None
        Identifier for newly minted tokens, or ``None`` without a signer.
    verification_keys : Mapping[str, Ed25519PublicKey]
        Trusted public keys indexed by exact key identifier.
    accept_legacy_hmac : bool
        Whether the migration-window HMAC verifier remains enabled.
    """

    private_key: Ed25519PrivateKey | None
    active_kid: str | None
    verification_keys: Mapping[str, Ed25519PublicKey]
    accept_legacy_hmac: bool

    @property
    def signing_enabled(self) -> bool:
        """Return whether newly minted tokens can use Ed25519.

        Returns
        -------
        bool
            ``True`` when an active private key is loaded.
        """
        return self.private_key is not None


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64url_decode(value: str, *, label: str, expected_length: int | None = None) -> bytes:
    if not value or not value.isascii():
        raise ValueError(f"{label} must be non-empty URL-safe base64")
    if "=" in value:
        raise ValueError(f"{label} must be unpadded URL-safe base64")
    try:
        raw = base64.b64decode(
            value + "=" * (-len(value) % 4),
            altchars=b"-_",
            validate=True,
        )
    except (ValueError, binascii.Error) as exc:
        raise ValueError(f"{label} must be URL-safe base64") from exc
    if _b64url_encode(raw) != value:
        raise ValueError(f"{label} must use canonical URL-safe base64")
    if expected_length is not None and len(raw) != expected_length:
        raise ValueError(f"{label} must decode to {expected_length} bytes")
    return raw


def _json_object(raw: bytes, *, label: str) -> dict[str, Any]:
    def reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"{label} contains duplicate key {key!r}")
            result[key] = value
        return result

    def reject_non_finite(value: str) -> None:
        raise ValueError(f"{label} contains non-finite number {value!r}")

    try:
        value = json.loads(
            raw,
            object_pairs_hook=reject_duplicates,
            parse_constant=reject_non_finite,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{label} must be a JSON object") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a JSON object")
    return value


def _validate_kid(kid: object) -> str:
    if not isinstance(kid, str) or _KID_RE.fullmatch(kid) is None:
        raise TokenSigningConfigurationError(
            "FLUCTARA_TOKEN_SIGNING_KID must be 1-64 ASCII letters, digits, "
            "dot, underscore, or hyphen"
        )
    return kid


def _private_key(encoded: str) -> Ed25519PrivateKey:
    try:
        raw = _b64url_decode(
            encoded.strip(),
            label="FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY",
            expected_length=32,
        )
        return Ed25519PrivateKey.from_private_bytes(raw)
    except ValueError as exc:
        raise TokenSigningConfigurationError(str(exc)) from exc


def _public_key(encoded: object, *, kid: str) -> Ed25519PublicKey:
    if not isinstance(encoded, str):
        raise TokenSigningConfigurationError(
            f"FLUCTARA_TOKEN_VERIFY_KEYS[{kid!r}] must be a base64 string"
        )
    try:
        raw = _b64url_decode(
            encoded.strip(),
            label=f"FLUCTARA_TOKEN_VERIFY_KEYS[{kid!r}]",
            expected_length=32,
        )
        return Ed25519PublicKey.from_public_bytes(raw)
    except ValueError as exc:
        raise TokenSigningConfigurationError(str(exc)) from exc


def _verification_keys(encoded: str | None) -> dict[str, Ed25519PublicKey]:
    if encoded is None or not encoded.strip():
        return {}
    try:
        values = _json_object(encoded.encode(), label="FLUCTARA_TOKEN_VERIFY_KEYS")
    except ValueError as exc:
        raise TokenSigningConfigurationError(str(exc)) from exc
    keys: dict[str, Ed25519PublicKey] = {}
    for raw_kid, raw_key in values.items():
        kid = _validate_kid(raw_kid)
        keys[kid] = _public_key(raw_key, kid=kid)
    return keys


@lru_cache(maxsize=1)
def _settings_from_values(
    encoded_private: str | None,
    configured_kid: str | None,
    encoded_verification_keys: str | None,
    accept_legacy_hmac: bool,
) -> TokenSigningSettings:
    verification_keys = _verification_keys(encoded_verification_keys)

    if not encoded_private or not encoded_private.strip():
        if configured_kid and configured_kid.strip():
            raise TokenSigningConfigurationError(
                "FLUCTARA_TOKEN_SIGNING_KID requires FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY"
            )
        return TokenSigningSettings(
            private_key=None,
            active_kid=None,
            verification_keys=MappingProxyType(verification_keys),
            accept_legacy_hmac=accept_legacy_hmac,
        )

    kid = _validate_kid(configured_kid.strip() if configured_kid else None)
    private_key = _private_key(encoded_private)
    derived_public = private_key.public_key()
    configured_public = verification_keys.get(kid)
    if configured_public is not None:
        probe = b"fluctara-active-key-consistency"
        signature = private_key.sign(probe)
        try:
            configured_public.verify(signature, probe)
        except InvalidSignature as exc:
            raise TokenSigningConfigurationError(
                f"FLUCTARA_TOKEN_VERIFY_KEYS[{kid!r}] does not match the active private key"
            ) from exc
    verification_keys[kid] = derived_public
    return TokenSigningSettings(
        private_key=private_key,
        active_kid=kid,
        verification_keys=MappingProxyType(verification_keys),
        accept_legacy_hmac=accept_legacy_hmac,
    )


def load_token_signing_settings() -> TokenSigningSettings:
    """Load and validate the current environment-backed key set.

    The environment tuple is read on every operation so a controlled change is
    observed immediately. Parsing is cached only for the most recent exact tuple;
    a rotation replaces the cached settings instead of retaining old private keys.

    Returns
    -------
    TokenSigningSettings
        Parsed active signer, verification key ring, and migration policy.

    Notes
    -----
    ``TokenSigningConfigurationError`` — If any key, key identifier, or key map is
    malformed or inconsistent.

    ``RuntimeError`` — If the legacy-HMAC flag is not a recognised boolean.
    """
    return _settings_from_values(
        token_signing_private_key(),
        token_signing_kid(),
        token_verify_keys(),
        token_accept_legacy_hmac(),
    )


def validate_token_signing_configuration() -> TokenSigningSettings:
    """Validate the service's mint-and-verify configuration at startup.

    Returns
    -------
    TokenSigningSettings
        Fully parsed service settings.

    Raises
    ------
    TokenSigningConfigurationError
        If the service could mint only HMAC tokens while refusing to verify them,
        or if key configuration is invalid.

    Notes
    -----
    ``RuntimeError`` — If the legacy-HMAC flag is not a recognised boolean.
    """
    settings = load_token_signing_settings()
    if not settings.signing_enabled and not settings.accept_legacy_hmac:
        raise TokenSigningConfigurationError(
            "FLUCTARA_TOKEN_ACCEPT_LEGACY_HMAC=false requires an active Ed25519 signing key"
        )
    return settings


def sign_payload(payload: dict[str, Any], settings: TokenSigningSettings) -> str:
    """Return a version-2 Ed25519 compact token for ``payload``.

    Parameters
    ----------
    payload : dict[str, Any]
        JSON-compatible claims to sign.
    settings : TokenSigningSettings
        Parsed settings containing an active private key and key identifier.

    Returns
    -------
    str
        Protected-header, payload, and signature segments joined by dots.

    Raises
    ------
    TokenSigningConfigurationError
        If no active private key is configured.
    ValueError
        If claims are not strict JSON or exceed compact-format limits.
    """
    if settings.private_key is None or settings.active_kid is None:
        raise TokenSigningConfigurationError("no active Ed25519 signing key is configured")
    header = {**_HEADER, "kid": settings.active_kid}
    header_b64 = _b64url_encode(
        json.dumps(header, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()
    )
    payload_b64 = _b64url_encode(
        json.dumps(payload, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()
    )
    if len(header_b64) > _MAX_HEADER_B64 or len(payload_b64) > _MAX_PAYLOAD_B64:
        raise ValueError("token header or payload exceeds the compact-format limit")
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    signature_b64 = _b64url_encode(settings.private_key.sign(signing_input))
    return f"{header_b64}.{payload_b64}.{signature_b64}"


def verify_payload(token: str, settings: TokenSigningSettings) -> dict[str, Any] | None:
    """Verify a version-2 Ed25519 token and return its signed payload.

    Parameters
    ----------
    token : str
        Three-part compact token received from a caller.
    settings : TokenSigningSettings
        Parsed settings containing trusted public keys.

    Returns
    -------
    dict[str, Any] | None
        Signed JSON object when the protected header, ``kid``, signature, and
        encoding are valid; otherwise ``None``.
    """
    parts = token.split(".")
    if len(parts) != 3:
        return None
    header_b64, payload_b64, signature_b64 = parts
    if (
        len(header_b64) > _MAX_HEADER_B64
        or len(payload_b64) > _MAX_PAYLOAD_B64
        or len(signature_b64) > _MAX_SIGNATURE_B64
    ):
        return None
    try:
        header = _json_object(
            _b64url_decode(header_b64, label="token header"), label="token header"
        )
        if set(header) != _HEADER_KEYS or any(
            header.get(key) != value for key, value in _HEADER.items()
        ):
            return None
        kid = header.get("kid")
        if not isinstance(kid, str) or _KID_RE.fullmatch(kid) is None:
            return None
        public_key = settings.verification_keys.get(kid)
        if public_key is None:
            return None
        signature = _b64url_decode(
            signature_b64,
            label="token signature",
            expected_length=64,
        )
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        public_key.verify(signature, signing_input)
        return _json_object(
            _b64url_decode(payload_b64, label="token payload"), label="token payload"
        )
    except InvalidSignature, ValueError:
        return None
