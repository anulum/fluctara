# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Resonance Card Ed25519 keyring, key-set publication and revocation
"""Ed25519 signing and verification keys for Resonance Cards, loaded from the environment."""

from __future__ import annotations

import base64
import binascii
import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from pydantic import BaseModel, ConfigDict, Field

RESONANCE_CARD_KEYS_SCHEMA_V1: Literal["fluctara.resonance-card-keys.v1"] = (
    "fluctara.resonance-card-keys.v1"
)
"""Schema version for the published Resonance Card Ed25519 verification key set."""

CARD_SIGNING_KEY_ENV = "FLUCTARA_RESONANCE_CARD_SIGNING_KEY"
"""Environment variable holding the 32-byte raw Ed25519 seed (base64url)."""

CARD_KEY_ID_ENV = "FLUCTARA_RESONANCE_CARD_KEY_ID"
"""Environment variable holding the active key identifier (``kid``)."""

CARD_VERIFY_KEYS_ENV = "FLUCTARA_RESONANCE_CARD_VERIFY_KEYS"
"""Environment variable holding retired/rotated public keys as JSON ``{kid: b64url}``."""

CARD_REVOKED_KEYS_ENV = "FLUCTARA_RESONANCE_CARD_REVOKED_KEYS"
"""Environment variable holding revoked key IDs as JSON array or comma-separated list."""

_KEY_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,32}$")


class ResonanceCardUnavailable(RuntimeError):
    """Signing keys are missing, malformed, or revoked."""


class ResonanceCardKey(BaseModel):
    """One public Ed25519 key published for client-side Resonance Card verification."""

    model_config = ConfigDict(extra="forbid")

    key_id: str = Field(pattern=r"^[A-Za-z0-9._-]{1,32}$")
    public_key_base64url: str = Field(min_length=43, max_length=43)


class ResonanceCardKeySet(BaseModel):
    """Published versioned Resonance Card public keys and explicit revocation list."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["fluctara.resonance-card-keys.v1"] = RESONANCE_CARD_KEYS_SCHEMA_V1
    keys: list[ResonanceCardKey]
    revoked_key_ids: list[str] = Field(default_factory=list)


@dataclass(frozen=True, slots=True)
class ResonanceCardKeyring:
    """Loaded Ed25519 signing/verification keys and revoked key identifiers."""

    key_id: str | None
    private_key: None | Ed25519PrivateKey
    public_keys: Mapping[str, Ed25519PublicKey]
    revoked_key_ids: frozenset[str]


def b64url_encode(raw: bytes) -> str:
    """Encode ``raw`` as unpadded base64url text."""
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def b64url_decode(value: str, expected_length: int | None = None) -> bytes:
    """Decode canonical unpadded base64url ``value``, optionally of an exact byte length.

    Parameters
    ----------
    value : str
        Input value to validate or record.
    expected_length : int | None
        Required number of decoded bytes.

    Returns
    -------
    bytes
        Decoded bytes of the required length.

    Raises
    ------
    ValueError
        If ``value`` is not canonical base64url or decodes to a different length.
    """
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (binascii.Error, ValueError) as exc:
        raise ValueError("malformed base64url") from exc
    if b64url_encode(raw) != value or (expected_length is not None and len(raw) != expected_length):
        raise ValueError("malformed base64url")
    return raw


def _public_bytes(key: Ed25519PublicKey) -> bytes:
    return key.public_bytes(Encoding.Raw, PublicFormat.Raw)


def _parse_revoked_ids(raw: str) -> frozenset[str]:
    cleaned = raw.strip()
    if not cleaned:
        return frozenset()
    if cleaned.startswith("["):
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise ResonanceCardUnavailable("malformed revoked key list") from exc
        if not isinstance(parsed, list) or not all(isinstance(x, str) for x in parsed):
            raise ResonanceCardUnavailable("malformed revoked key list")
        items = [x.strip() for x in parsed if x.strip()]
    else:
        items = [part.strip() for part in cleaned.split(",") if part.strip()]
    for kid in items:
        if not _KEY_ID_RE.match(kid):
            raise ResonanceCardUnavailable("malformed revoked key id")
    return frozenset(items)


def load_resonance_card_keyring(
    environ: Mapping[str, str] | None = None,
) -> ResonanceCardKeyring:
    """Load the Resonance Card Ed25519 keyring and revocation list from ``environ``."""
    env = os.environ if environ is None else environ
    revoked = _parse_revoked_ids(env.get(CARD_REVOKED_KEYS_ENV, ""))
    public: dict[str, Ed25519PublicKey] = {}
    retired = env.get(CARD_VERIFY_KEYS_ENV, "").strip()
    if retired:
        try:
            parsed = json.loads(retired)
        except json.JSONDecodeError as exc:
            raise ResonanceCardUnavailable("malformed verify keys JSON") from exc
        if not isinstance(parsed, dict):
            raise ResonanceCardUnavailable("malformed verify keys JSON")
        for kid, encoded in parsed.items():
            if not _KEY_ID_RE.match(str(kid)) or not isinstance(encoded, str):
                raise ResonanceCardUnavailable("malformed verify key entry")
            try:
                public[str(kid)] = Ed25519PublicKey.from_public_bytes(b64url_decode(encoded, 32))
            except ValueError as exc:
                raise ResonanceCardUnavailable("malformed verify public key") from exc
    seed = env.get(CARD_SIGNING_KEY_ENV, "").strip()
    if not seed:
        return ResonanceCardKeyring(None, None, public, revoked)
    key_id = env.get(CARD_KEY_ID_ENV, "").strip()
    if not _KEY_ID_RE.match(key_id):
        raise ResonanceCardUnavailable("signing key requires a valid key_id")
    try:
        private = Ed25519PrivateKey.from_private_bytes(b64url_decode(seed, 32))
    except ValueError as exc:
        raise ResonanceCardUnavailable("malformed signing key seed") from exc
    active_pub = private.public_key()
    if key_id in public and _public_bytes(public[key_id]) != _public_bytes(active_pub):
        raise ResonanceCardUnavailable("retired verify key conflicts with active key_id")
    public[key_id] = active_pub
    return ResonanceCardKeyring(key_id, private, public, revoked)


def public_card_key_set(keyring: ResonanceCardKeyring) -> ResonanceCardKeySet:
    """Export public verification keys and revoked key IDs (never private key material)."""
    return ResonanceCardKeySet(
        keys=[
            ResonanceCardKey(key_id=kid, public_key_base64url=b64url_encode(_public_bytes(pub)))
            for kid, pub in sorted(keyring.public_keys.items())
        ],
        revoked_key_ids=sorted(keyring.revoked_key_ids),
    )
