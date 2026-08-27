# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Edge Runtime Authenticated Encryption
"""Canonical JSON and AES-GCM custody for local edge-runtime values."""

from __future__ import annotations

import hashlib
import json
import os
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAX_EDGE_PAYLOAD_BYTES = 65_536
_NONCE_BYTES = 12


class EdgeCodecError(ValueError):
    """A local edge value cannot be authenticated, decrypted, or bounded."""


def require_edge_key(key: bytes) -> bytes:
    """Return one valid AES-256 key or fail closed."""

    if len(key) != 32:
        raise EdgeCodecError("edge encryption key must contain exactly 32 bytes")
    return key


def canonical_json(value: Any) -> bytes:
    """Serialize a JSON-compatible value into canonical UTF-8 bytes."""

    try:
        encoded = json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode()
    except (TypeError, ValueError) as exc:
        raise EdgeCodecError("edge payload must be finite canonical JSON") from exc
    if len(encoded) > MAX_EDGE_PAYLOAD_BYTES:
        raise EdgeCodecError("edge payload exceeds the encrypted queue ceiling")
    return encoded


def sha256_hex(value: bytes) -> str:
    """Return a lowercase SHA-256 digest without a prefix."""

    return hashlib.sha256(value).hexdigest()


def seal_json(key: bytes, aad: bytes, value: Any) -> tuple[bytes, bytes, str]:
    """Encrypt one bounded canonical JSON payload with random-nonce AES-GCM."""

    plaintext = canonical_json(value)
    nonce = os.urandom(_NONCE_BYTES)
    ciphertext = AESGCM(require_edge_key(key)).encrypt(nonce, plaintext, aad)
    return nonce, ciphertext, sha256_hex(plaintext)


def open_json(key: bytes, aad: bytes, nonce: bytes, ciphertext: bytes) -> Any:
    """Authenticate and decode one encrypted edge payload."""

    if len(nonce) != _NONCE_BYTES or not ciphertext:
        raise EdgeCodecError("edge ciphertext envelope is invalid")
    try:
        plaintext = AESGCM(require_edge_key(key)).decrypt(nonce, ciphertext, aad)
        return json.loads(plaintext)
    except (InvalidTag, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise EdgeCodecError("edge ciphertext authentication failed") from exc


__all__ = [
    "EdgeCodecError",
    "MAX_EDGE_PAYLOAD_BYTES",
    "canonical_json",
    "open_json",
    "require_edge_key",
    "seal_json",
    "sha256_hex",
]
