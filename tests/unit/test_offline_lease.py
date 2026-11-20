# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline listening lease signing and verification
"""Leases are signed over their exact payload bytes and verified offline by the same rules."""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from fluctara.billing.listening_policy import ListeningPolicy
from fluctara.billing.offline_lease import (
    KEY_ID_ENV,
    MAX_LEASE_SECONDS,
    SIGNING_KEY_ENV,
    VERIFY_KEYS_ENV,
    OfflineLeasePeriodEnded,
    OfflineLeaseRefused,
    OfflineLeaseUnavailable,
    account_digest,
    issue_offline_lease,
    load_offline_lease_keyring,
    public_lease_keys,
    verify_offline_lease,
)

NOW = datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
PRO = ListeningPolicy("PRO", 7200, None, True, None)


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _seed() -> tuple[str, str]:
    key = Ed25519PrivateKey.generate()
    seed = key.private_bytes_raw()
    public = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return _b64(seed), _b64(public)


def _env(seed: str, kid: str = "lease-1", retired: str | None = None) -> dict[str, str]:
    env = {SIGNING_KEY_ENV: seed, KEY_ID_ENV: kid}
    if retired is not None:
        env[VERIFY_KEYS_ENV] = retired
    return env


def test_account_digest_is_domain_separated() -> None:
    """The lease names the account only by a prefixed SHA-256 digest."""
    expected = hashlib.sha256(b"fluctara.offline-account.v1:listener").hexdigest()
    assert account_digest("listener") == expected
    assert account_digest("listener") != hashlib.sha256(b"listener").hexdigest()


def test_keyring_reads_active_and_retired_keys() -> None:
    """The active key is installed under its id; retired keys stay for verification."""
    seed, public = _seed()
    _, old_public = _seed()
    empty = load_offline_lease_keyring({})
    assert (empty.key_id, empty.private_key, dict(empty.public_keys)) == (None, None, {})
    retired_only = load_offline_lease_keyring(
        {VERIFY_KEYS_ENV: json.dumps({"lease-0": old_public})}
    )
    assert list(retired_only.public_keys) == ["lease-0"]
    ring = load_offline_lease_keyring(
        _env(seed, retired=json.dumps({"lease-0": old_public, "lease-1": public}))
    )
    listed = public_lease_keys(ring).keys
    assert [(k.key_id, k.public_key_base64url) for k in listed] == [
        ("lease-0", old_public),
        ("lease-1", public),
    ]


@pytest.mark.parametrize(
    "env",
    [
        {VERIFY_KEYS_ENV: "{not json"},
        {VERIFY_KEYS_ENV: "[]"},
        {VERIFY_KEYS_ENV: json.dumps({"bad id!": "x"})},
        {VERIFY_KEYS_ENV: json.dumps({"lease-0": 7})},
        {VERIFY_KEYS_ENV: json.dumps({"lease-0": "AA"})},
        {VERIFY_KEYS_ENV: json.dumps({"lease-0": "not base64!"})},
        {SIGNING_KEY_ENV: "A" * 43},
        {SIGNING_KEY_ENV: "A" * 43, KEY_ID_ENV: "bad id!"},
        {SIGNING_KEY_ENV: "A" * 42, KEY_ID_ENV: "lease-1"},
    ],
)
def test_malformed_configuration_makes_signing_unavailable(env: dict[str, str]) -> None:
    """Anything malformed fails closed instead of producing unverifiable leases."""
    with pytest.raises(OfflineLeaseUnavailable):
        load_offline_lease_keyring(env)


def test_a_retired_key_cannot_reuse_the_active_id() -> None:
    """A conflicting public key under the active id is refused."""
    seed, _ = _seed()
    _, other = _seed()
    with pytest.raises(OfflineLeaseUnavailable):
        load_offline_lease_keyring(_env(seed, retired=json.dumps({"lease-1": other})))


def test_a_lease_round_trips_and_is_clipped_to_the_membership() -> None:
    """A lease lasts a day, or until the membership ends if that is sooner."""
    seed, _ = _seed()
    ring = load_offline_lease_keyring(_env(seed))
    lease = issue_offline_lease(PRO, "listener", ring, NOW)
    payload = verify_offline_lease(lease, ring, "listener", NOW + timedelta(hours=1))
    assert payload is not None
    assert (payload.tier, payload.max_duration_s, payload.key_id) == ("PRO", 7200, "lease-1")
    assert payload.expires_at == (NOW + timedelta(seconds=MAX_LEASE_SECONDS)).isoformat().replace(
        "+00:00", "Z"
    )
    ending = ListeningPolicy("PREMIUM", 3600, None, True, "2026-11-20T10:00:00Z")
    clipped = verify_offline_lease(
        issue_offline_lease(ending, "listener", ring, NOW), ring, "listener", NOW
    )
    assert clipped is not None and clipped.expires_at == "2026-11-20T10:00:00Z"


def test_issuing_refuses_free_ended_and_keyless() -> None:
    """Free tiers, an ended period and a missing signing key all refuse."""
    seed, _ = _seed()
    ring = load_offline_lease_keyring(_env(seed))
    with pytest.raises(OfflineLeaseRefused):
        issue_offline_lease(ListeningPolicy("FREE", 1200, 3, False, None), "listener", ring, NOW)
    with pytest.raises(OfflineLeasePeriodEnded):
        issue_offline_lease(
            ListeningPolicy("PRO", 7200, None, True, "2026-11-20T08:00:00Z"), "listener", ring, NOW
        )
    with pytest.raises(OfflineLeaseUnavailable):
        issue_offline_lease(PRO, "listener", load_offline_lease_keyring({}), NOW)


def test_verification_fails_closed() -> None:
    """Tampering, another account, the wrong time or an unknown key all yield nothing."""
    seed, _ = _seed()
    ring = load_offline_lease_keyring(_env(seed))
    lease = issue_offline_lease(PRO, "listener", ring, NOW)
    signature = bytearray(base64.urlsafe_b64decode(lease.signature_base64url + "=="))
    signature[0] ^= 1
    flipped = lease.model_copy(update={"signature_base64url": _b64(bytes(signature))})
    payload = json.loads(base64.urlsafe_b64decode(lease.payload_base64url + "=="))
    payload["max_duration_s"] = 999_999
    tampered = lease.model_copy(update={"payload_base64url": _b64(json.dumps(payload).encode())})
    unknown = lease.model_copy(update={"key_id": "lease-9"})
    garbled = lease.model_copy(update={"payload_base64url": "A"})
    for candidate in (flipped, tampered, unknown, garbled):
        assert verify_offline_lease(candidate, ring, "listener", NOW) is None
    assert verify_offline_lease(lease, ring, "someone-else", NOW) is None
    assert verify_offline_lease(lease, ring, "listener", NOW - timedelta(seconds=1)) is None
    late = NOW + timedelta(seconds=MAX_LEASE_SECONDS)
    assert verify_offline_lease(lease, ring, "listener", late) is None


def test_a_payload_must_name_the_key_that_signed_it() -> None:
    """A valid signature under another configured key id than the payload names is refused."""
    seed, _ = _seed()
    lease = issue_offline_lease(
        PRO, "listener", load_offline_lease_keyring(_env(seed, "lease-b")), NOW
    )
    renamed = load_offline_lease_keyring(_env(seed, "lease-z"))
    moved = lease.model_copy(update={"key_id": "lease-z"})
    assert verify_offline_lease(moved, renamed, "listener", NOW) is None
