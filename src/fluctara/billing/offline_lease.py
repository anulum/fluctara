# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline Listening Lease Signing
"""Ed25519 signing and verification of offline listening leases.

Key material is raw Ed25519 bytes as unpadded URL-safe base64, kept apart from the session
token keys so that one rotation never affects the other:

* ``FLUCTARA_OFFLINE_LEASE_SIGNING_KEY`` — 32-byte private seed of the active key.
* ``FLUCTARA_OFFLINE_LEASE_KEY_ID`` — identifier of the active key.
* ``FLUCTARA_OFFLINE_LEASE_VERIFY_KEYS`` — optional JSON object of key id to 32-byte public
  key, for keys retired during a rotation window.

Without a signing key no lease is issued. A malformed or conflicting configuration makes
signing unavailable rather than producing leases a client could not verify.

A lease lasts at most :data:`MAX_LEASE_SECONDS` and never beyond the membership's
``valid_until``. It binds the account as ``sha256("fluctara.offline-account.v1:" + user_id)``.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from pydantic import ValidationError

from fluctara.billing.listening_policy import ListeningPolicy
from fluctara.contracts.offline_lease import (
    OFFLINE_LEASE_SCHEMA_V1,
    OfflineLeaseKey,
    OfflineLeaseKeys,
    OfflineListeningLeasePayload,
    SignedOfflineListeningLease,
)

SIGNING_KEY_ENV = "FLUCTARA_OFFLINE_LEASE_SIGNING_KEY"
"""Environment variable holding the active private seed."""
KEY_ID_ENV = "FLUCTARA_OFFLINE_LEASE_KEY_ID"
"""Environment variable naming the active key."""
VERIFY_KEYS_ENV = "FLUCTARA_OFFLINE_LEASE_VERIFY_KEYS"
"""Environment variable holding retired public keys as JSON."""
MAX_LEASE_SECONDS = 86_400
"""Longest a lease lasts, in seconds."""
ACCOUNT_DOMAIN = "fluctara.offline-account.v1:"
"""Prefix hashed with the account id to bind a lease to its account."""

_KEY_ID = re.compile(r"[A-Za-z0-9._-]{1,64}\Z")


class OfflineLeaseUnavailable(RuntimeError):
    """Leases cannot be signed or verified with the configured keys."""


class OfflineLeaseRefused(ValueError):
    """The membership does not allow an offline lease."""


class OfflineLeasePeriodEnded(OfflineLeaseRefused):
    """The membership period ends before a lease could start."""


@dataclass(frozen=True)
class OfflineLeaseKeyring:
    """The active signing key, if any, and every public key a lease may name."""

    key_id: str | None
    private_key: Ed25519PrivateKey | None
    public_keys: Mapping[str, Ed25519PublicKey]


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(value: str, expected_length: int | None = None) -> bytes:
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (binascii.Error, ValueError) as exc:
        raise OfflineLeaseUnavailable("malformed base64") from exc
    if _b64url_encode(raw) != value or (
        expected_length is not None and len(raw) != expected_length
    ):
        raise OfflineLeaseUnavailable("malformed base64")
    return raw


def _public_bytes(key: Ed25519PublicKey) -> bytes:
    return key.public_bytes(Encoding.Raw, PublicFormat.Raw)


def load_offline_lease_keyring(environ: Mapping[str, str] | None = None) -> OfflineLeaseKeyring:
    """Read the lease keys from ``environ`` (the process environment by default).

    Parameters
    ----------
    environ : Mapping[str, str] | None
        Environment mapping from which to load offline lease keys.

    Returns
    -------
    OfflineLeaseKeyring
        Configured signing keys for offline listening.

    Raises
    ------
    OfflineLeaseUnavailable
        A value is malformed, a key id is invalid, the signing key has no id, or a retired
        key reuses the active id with a different public key.
    """
    env = os.environ if environ is None else environ
    public: dict[str, Ed25519PublicKey] = {}
    retired = env.get(VERIFY_KEYS_ENV, "").strip()
    if retired:
        try:
            parsed = json.loads(retired)
        except json.JSONDecodeError as exc:
            raise OfflineLeaseUnavailable("malformed retired keys") from exc
        if not isinstance(parsed, dict):
            raise OfflineLeaseUnavailable("malformed retired keys")
        for kid, encoded in parsed.items():
            if not _KEY_ID.match(kid) or not isinstance(encoded, str):
                raise OfflineLeaseUnavailable("malformed retired key")
            public[kid] = Ed25519PublicKey.from_public_bytes(_b64url_decode(encoded, 32))
    seed = env.get(SIGNING_KEY_ENV, "").strip()
    if not seed:
        return OfflineLeaseKeyring(None, None, public)
    key_id = env.get(KEY_ID_ENV, "").strip()
    if not _KEY_ID.match(key_id):
        raise OfflineLeaseUnavailable("the signing key needs a valid key id")
    private = Ed25519PrivateKey.from_private_bytes(_b64url_decode(seed, 32))
    active = private.public_key()
    if key_id in public and _public_bytes(public[key_id]) != _public_bytes(active):
        raise OfflineLeaseUnavailable("a retired key reuses the active key id")
    public[key_id] = active
    return OfflineLeaseKeyring(key_id, private, public)


def account_digest(user_id: str) -> str:
    """Return the account binding of a lease: SHA-256 of the domain prefix and the id."""
    return hashlib.sha256((ACCOUNT_DOMAIN + user_id).encode("utf-8")).hexdigest()


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def issue_offline_lease(
    policy: ListeningPolicy,
    user_id: str,
    keyring: OfflineLeaseKeyring,
    now: datetime | None = None,
) -> SignedOfflineListeningLease:
    """Sign a lease for ``user_id`` under ``policy``.

    Parameters
    ----------
    policy : ListeningPolicy
        Listening entitlement governing the offline lease.
    user_id : str
        Account identifier used to scope the operation.
    keyring : OfflineLeaseKeyring
        Keys available for signing the document.
    now : datetime | None
        Clock or reference time for the operation.

    Returns
    -------
    SignedOfflineListeningLease
        Signed lease carrying the account's offline listening entitlement.

    Raises
    ------
    OfflineLeasePeriodEnded
        The membership ends before a lease could start.
    OfflineLeaseRefused
        The policy does not allow offline listening.
    OfflineLeaseUnavailable
        No signing key is configured.
    """
    if not policy.offline_allowed:
        raise OfflineLeaseRefused("offline listening is not part of this membership")
    if keyring.private_key is None or keyring.key_id is None:
        raise OfflineLeaseUnavailable("no signing key is configured")
    issued = now or datetime.now(UTC)
    expires = issued + timedelta(seconds=MAX_LEASE_SECONDS)
    if policy.valid_until is not None:
        valid_until = datetime.fromisoformat(policy.valid_until.replace("Z", "+00:00"))
        expires = min(expires, valid_until)
    if expires <= issued:
        raise OfflineLeasePeriodEnded("the membership ends before a lease could start")
    payload = OfflineListeningLeasePayload.model_validate(
        {
            "schema_version": OFFLINE_LEASE_SCHEMA_V1,
            "lease_id": uuid.uuid4().hex,
            "account_sha256": account_digest(user_id),
            "tier": policy.tier,
            "max_duration_s": policy.max_duration_s,
            "issued_at": _iso(issued),
            "expires_at": _iso(expires),
            "key_id": keyring.key_id,
        }
    )
    raw = payload.model_dump_json().encode("utf-8")
    return SignedOfflineListeningLease(
        payload_base64url=_b64url_encode(raw),
        signature_base64url=_b64url_encode(keyring.private_key.sign(raw)),
        key_id=keyring.key_id,
    )


def verify_offline_lease(
    lease: SignedOfflineListeningLease,
    keyring: OfflineLeaseKeyring,
    user_id: str,
    now: datetime | None = None,
) -> OfflineListeningLeasePayload | None:
    """Return the payload of a valid, current lease for ``user_id``; ``None`` otherwise.

    The signature is checked over the exact payload bytes with the key the lease names,
    which must be a configured key; the payload's key id, account digest and validity window
    must then match. This is the check the client repeats offline.
    """
    key = keyring.public_keys.get(lease.key_id)
    if key is None:
        return None
    try:
        raw = _b64url_decode(lease.payload_base64url)
        key.verify(_b64url_decode(lease.signature_base64url, 64), raw)
        payload = OfflineListeningLeasePayload.model_validate_json(raw)
    except OfflineLeaseUnavailable, InvalidSignature, ValidationError:
        return None
    moment = now or datetime.now(UTC)
    issued = datetime.fromisoformat(payload.issued_at.replace("Z", "+00:00"))
    expires = datetime.fromisoformat(payload.expires_at.replace("Z", "+00:00"))
    if (
        payload.key_id != lease.key_id
        or payload.account_sha256 != account_digest(user_id)
        or not issued <= moment < expires
    ):
        return None
    return payload


def public_lease_keys(keyring: OfflineLeaseKeyring) -> OfflineLeaseKeys:
    """List every key a client may pin, sorted by key id."""
    return OfflineLeaseKeys(
        keys=[
            OfflineLeaseKey(key_id=kid, public_key_base64url=_b64url_encode(_public_bytes(key)))
            for kid, key in sorted(keyring.public_keys.items())
        ]
    )
