# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Hypothesis property qualification for billing invariants
"""Exercise offline Ed25519 leases, durable grant authority and Polar webhook signatures."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from hypothesis import example, given, settings
from hypothesis import strategies as st
from standardwebhooks import Webhook

from fluctara.billing.grant_authority_store import GrantAction, GrantAuthorityStore, GrantConflict
from fluctara.billing.listening_policy import ListeningPolicy
from fluctara.billing.offline_lease import (
    KEY_ID_ENV,
    MAX_LEASE_SECONDS,
    SIGNING_KEY_ENV,
    VERIFY_KEYS_ENV,
    OfflineLeasePeriodEnded,
    OfflineLeaseRefused,
    account_digest,
    issue_offline_lease,
    load_offline_lease_keyring,
    public_lease_keys,
    verify_offline_lease,
)
from fluctara.billing.sqlite_store import SQLiteBillingStore
from fluctara.contracts.offline_lease import SignedOfflineListeningLease
from fluctara.platform.polar_signatures import PolarSignatureError, verify_polar_signature

_KEY_IDS = st.from_regex(r"[A-Za-z0-9][A-Za-z0-9._-]{0,19}", fullmatch=True)
_USER_IDS = st.from_regex(r"usr-[a-z0-9]{4,16}", fullmatch=True)
_EMAILS = st.from_regex(r"[a-z][a-z0-9]{2,12}@example\.invalid", fullmatch=True)
_SHA256 = st.from_regex(r"[0-9a-f]{64}", fullmatch=True)


def _b64url(raw: bytes) -> str:
    """Encode raw bytes as unpadded URL-safe base64."""
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _flip_char(text: str, index: int) -> str:
    """Mutate one base64url character deterministically at ``index``."""
    pos = index % len(text)
    replacement = "A" if text[pos] != "A" else "B"
    return text[:pos] + replacement + text[pos + 1 :]


@settings(max_examples=64, derandomize=True)
@example(
    seed=bytes(range(32)),
    next_seed=bytes(range(32, 64)),
    key_id="k-2026-01",
    user_id="usr-owner1",
    horizon_s=3600,
    tamper_idx=0,
)
@example(
    seed=bytes([7] * 32),
    next_seed=bytes([9] * 32),
    key_id="k-2026-02",
    user_id="usr-owner2",
    horizon_s=MAX_LEASE_SECONDS * 2,
    tamper_idx=17,
)
@given(
    seed=st.binary(min_size=32, max_size=32),
    next_seed=st.binary(min_size=32, max_size=32),
    key_id=_KEY_IDS,
    user_id=_USER_IDS,
    horizon_s=st.integers(min_value=120, max_value=MAX_LEASE_SECONDS * 3),
    tamper_idx=st.integers(min_value=0, max_value=127),
)
def test_offline_lease_roundtrip_window_rotation_and_tamper_refusal(
    seed: bytes,
    next_seed: bytes,
    key_id: str,
    user_id: str,
    horizon_s: int,
    tamper_idx: int,
) -> None:
    """Offline leases bind account, expiry window, rotation keys and reject any tamper."""
    issued = datetime(2026, 12, 14, 3, 0, 0, tzinfo=UTC)
    valid_until = issued + timedelta(seconds=horizon_s)
    policy = ListeningPolicy(
        tier="PRO",
        max_duration_s=3600,
        sessions_per_week=None,
        offline_allowed=True,
        valid_until=valid_until.isoformat().replace("+00:00", "Z"),
    )
    keyring = load_offline_lease_keyring({SIGNING_KEY_ENV: _b64url(seed), KEY_ID_ENV: key_id})
    lease = issue_offline_lease(policy, user_id, keyring, now=issued)

    expected_expiry = min(issued + timedelta(seconds=MAX_LEASE_SECONDS), valid_until)
    verified = verify_offline_lease(lease, keyring, user_id, now=issued)
    assert verified is not None
    assert verified.account_sha256 == account_digest(user_id)
    assert verified.expires_at == expected_expiry.isoformat().replace("+00:00", "Z")
    assert (
        verify_offline_lease(lease, keyring, user_id, now=expected_expiry - timedelta(seconds=1))
        == verified
    )

    # Boundary refusals: before issued, at expiry, wrong account, unknown key id, tampered bytes.
    assert verify_offline_lease(lease, keyring, user_id, now=issued - timedelta(seconds=1)) is None
    assert verify_offline_lease(lease, keyring, user_id, now=expected_expiry) is None
    assert verify_offline_lease(lease, keyring, f"{user_id}-other", now=issued) is None

    tampered_payload = SignedOfflineListeningLease(
        payload_base64url=_flip_char(lease.payload_base64url, tamper_idx),
        signature_base64url=lease.signature_base64url,
        key_id=lease.key_id,
    )
    tampered_sig = SignedOfflineListeningLease(
        payload_base64url=lease.payload_base64url,
        signature_base64url=_flip_char(lease.signature_base64url, tamper_idx),
        key_id=lease.key_id,
    )
    unknown_kid = SignedOfflineListeningLease(
        payload_base64url=lease.payload_base64url,
        signature_base64url=lease.signature_base64url,
        key_id=f"{lease.key_id}-unknown",
    )
    assert verify_offline_lease(tampered_payload, keyring, user_id, now=issued) is None
    assert verify_offline_lease(tampered_sig, keyring, user_id, now=issued) is None
    assert verify_offline_lease(unknown_kid, keyring, user_id, now=issued) is None

    # Key rotation keeps previously issued leases verifiable through retired verify keys.
    old_pub = (
        Ed25519PrivateKey.from_private_bytes(seed)
        .public_key()
        .public_bytes(Encoding.Raw, PublicFormat.Raw)
    )
    rotated_id = f"{key_id}-next"
    rotated_keyring = load_offline_lease_keyring(
        {
            SIGNING_KEY_ENV: _b64url(next_seed),
            KEY_ID_ENV: rotated_id,
            VERIFY_KEYS_ENV: json.dumps({key_id: _b64url(old_pub)}),
        }
    )
    assert verify_offline_lease(lease, rotated_keyring, user_id, now=issued) == verified
    assert {k.key_id for k in public_lease_keys(rotated_keyring).keys} == {key_id, rotated_id}

    disallowed = ListeningPolicy("FREE", 600, 3, False, None)
    with pytest.raises(OfflineLeaseRefused):
        issue_offline_lease(disallowed, user_id, keyring, now=issued)
    ended = ListeningPolicy("PRO", 3600, None, True, issued.isoformat().replace("+00:00", "Z"))
    with pytest.raises(OfflineLeasePeriodEnded):
        issue_offline_lease(ended, user_id, keyring, now=issued)


@settings(max_examples=48, derandomize=True, deadline=None)
@example(
    email="member@example.invalid",
    user_id="usr-aaaa",
    tier="PRO",
    reason="research partner",
    op_apply="op-apply-1",
    op_revoke="op-revoke-1",
    preview="a" * 64,
)
@given(
    email=_EMAILS,
    user_id=_USER_IDS,
    tier=st.sampled_from(["PREMIUM", "PRO", "ENTERPRISE"]),
    reason=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789 -_", min_size=3, max_size=32),
    op_apply=st.from_regex(r"op-a-[a-z0-9]{4,12}", fullmatch=True),
    op_revoke=st.from_regex(r"op-r-[a-z0-9]{4,12}", fullmatch=True),
    preview=_SHA256,
)
def test_grant_authority_store_idempotence_conflict_and_revocation(
    email: str,
    user_id: str,
    tier: str,
    reason: str,
    op_apply: str,
    op_revoke: str,
    preview: str,
) -> None:
    """Grant actions replay idempotently, reject hijacks/conflicts and persist revocations."""
    store = SQLiteBillingStore(":memory:")
    try:
        authority = GrantAuthorityStore(store)
        apply_action = GrantAction(
            operation_id=op_apply,
            action="apply",
            target_user_id=user_id,
            email=email,
            tier=tier,
            reason=reason,
            operator_user_id="usr-admin",
            preview_sha256=preview,
        )
        receipt, replayed = authority.apply(apply_action)
        assert replayed is False
        assert receipt["operation_id"] == op_apply

        replay_receipt, replayed_again = authority.apply(apply_action)
        assert replayed_again is True
        assert replay_receipt == receipt

        # Reusing operation_id for different terms must conflict.
        conflicting_op = GrantAction(
            operation_id=op_apply,
            action="apply",
            target_user_id=user_id,
            email=email,
            tier=tier,
            reason=f"{reason}-changed",
            operator_user_id="usr-admin",
            preview_sha256=preview,
        )
        with pytest.raises(GrantConflict, match="Operation ID"):
            authority.apply(conflicting_op)

        # Binding another account to the same email must conflict.
        hijack_action = GrantAction(
            operation_id=f"{op_apply}-hijack",
            action="apply",
            target_user_id=f"{user_id}-other",
            email=email,
            tier=tier,
            reason=reason,
            operator_user_id="usr-admin",
            preview_sha256=preview,
        )
        with pytest.raises(GrantConflict, match="different account"):
            authority.apply(hijack_action)

        # Revocation removes active grant and records account-bound tombstone.
        revoke_action = GrantAction(
            operation_id=op_revoke,
            action="revoke",
            target_user_id=user_id,
            email=email,
            tier=tier,
            reason=reason,
            operator_user_id="usr-admin",
            preview_sha256=preview,
        )
        rev_receipt, rev_replayed = authority.apply(revoke_action)
        assert rev_replayed is False
        assert rev_receipt["action"] == "revoke"
        assert authority.read_grant(email) is None
        tombstone = authority.read_revocation(email)
        assert tombstone is not None
        assert tombstone["user_id"] == user_id
    finally:
        store.close()


@settings(max_examples=64, derandomize=True)
@example(
    secret_bytes=bytes(range(32)),
    msg_id="msg_polar_001",
    event_type="order.paid",
    amount_cents=1900,
    legacy_mode=False,
)
@example(
    secret_bytes=bytes([42] * 32),
    msg_id="msg_polar_002",
    event_type="subscription.active",
    amount_cents=4900,
    legacy_mode=True,
)
@given(
    secret_bytes=st.binary(min_size=32, max_size=32),
    msg_id=st.from_regex(r"msg_[a-z0-9]{4,16}", fullmatch=True),
    event_type=st.sampled_from(
        ["order.paid", "subscription.active", "subscription.canceled", "subscription.past_due"]
    ),
    amount_cents=st.integers(min_value=0, max_value=1_000_000),
    legacy_mode=st.booleans(),
)
def test_polar_standard_webhook_signature_accepts_authentic_and_rejects_tamper(
    secret_bytes: bytes,
    msg_id: str,
    event_type: str,
    amount_cents: int,
    legacy_mode: bool,
) -> None:
    """Polar webhook verification accepts valid signatures and rejects tampered payloads/secrets."""
    now = datetime.now(UTC)
    if legacy_mode:
        configured_secret = base64.b64encode(secret_bytes).decode("ascii")
        signing_secret = base64.b64encode(configured_secret.encode("utf-8")).decode("ascii")
    else:
        configured_secret = f"whsec_{base64.b64encode(secret_bytes).decode('ascii')}"
        signing_secret = configured_secret

    body_obj = {"type": event_type, "data": {"amount": amount_cents, "id": msg_id}}
    payload = json.dumps(body_obj, separators=(",", ":")).encode("utf-8")
    signature = Webhook(signing_secret).sign(msg_id, now, payload.decode("utf-8"))
    headers = {
        "webhook-id": msg_id,
        "webhook-timestamp": str(int(now.timestamp())),
        "webhook-signature": signature,
    }

    verified = verify_polar_signature(payload, headers, configured_secret)
    assert verified == body_obj

    tampered_payload = json.dumps(
        {"type": event_type, "data": {"amount": amount_cents + 1, "id": msg_id}},
        separators=(",", ":"),
    ).encode("utf-8")
    with pytest.raises(PolarSignatureError):
        verify_polar_signature(tampered_payload, headers, configured_secret)

    wrong_secret = (
        f"whsec_{base64.b64encode(bytes((b ^ 0xFF) for b in secret_bytes)).decode('ascii')}"
    )
    with pytest.raises(PolarSignatureError):
        verify_polar_signature(payload, headers, wrong_secret)

    stale_headers = {
        **headers,
        "webhook-timestamp": str(int((now - timedelta(hours=1)).timestamp())),
    }
    with pytest.raises(PolarSignatureError):
        verify_polar_signature(payload, stale_headers, configured_secret)
