# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline listening lease routes
"""A paid membership gets a signed lease; everything else gets a fixed refusal."""

from __future__ import annotations

import base64
from collections.abc import Iterator
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

import fluctara.api.v1.listening as listening
from fluctara.api.v1 import billing
from fluctara.billing.listening_policy import ListeningPolicy
from fluctara.billing.offline_lease import (
    KEY_ID_ENV,
    SIGNING_KEY_ENV,
    load_offline_lease_keyring,
    verify_offline_lease,
)
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.contracts.offline_lease import SignedOfflineListeningLease
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

BASE = "/api/v1/membership/listening"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """A signed-in client over a private billing database, with no lease key configured."""
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    for name in (SIGNING_KEY_ENV, KEY_ID_ENV, "FLUCTARA_OFFLINE_LEASE_VERIFY_KEYS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
    with TestClient(create_app()) as c:
        c.headers["Authorization"] = f"Bearer {create_token('listener', _AUTH_SECRET)}"
        yield c


def _configure_key(monkeypatch: pytest.MonkeyPatch) -> None:
    seed = Ed25519PrivateKey.generate().private_bytes_raw()
    monkeypatch.setenv(SIGNING_KEY_ENV, base64.urlsafe_b64encode(seed).rstrip(b"=").decode())
    monkeypatch.setenv(KEY_ID_ENV, "lease-1")


def _policy(monkeypatch: pytest.MonkeyPatch, policy: ListeningPolicy) -> None:
    monkeypatch.setattr(listening, "resolve_listening_policy", lambda request, user_id: policy)


def test_a_paid_membership_gets_a_lease_the_published_keys_verify(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lease verifies with the listed key and names the caller's tier and cap."""
    _configure_key(monkeypatch)
    _policy(monkeypatch, ListeningPolicy("PRO", 7200, None, True, None))
    answer = client.post(f"{BASE}/offline-lease")
    assert answer.status_code == 200
    lease = SignedOfflineListeningLease.model_validate(answer.json())
    keys = client.get(f"{BASE}/offline-keys").json()["keys"]
    assert [key["key_id"] for key in keys] == ["lease-1"]
    payload = verify_offline_lease(lease, load_offline_lease_keyring(), "listener")
    assert payload is not None and (payload.tier, payload.max_duration_s) == ("PRO", 7200)


def test_refusals_are_fixed_sentences(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Free, ended and keyless cases answer their fixed refusal."""
    _policy(monkeypatch, ListeningPolicy("PRO", 7200, None, True, None))
    keyless = client.post(f"{BASE}/offline-lease")
    assert (keyless.status_code, keyless.json()["detail"]) == (
        503,
        listening.OFFLINE_LEASE_UNAVAILABLE,
    )
    assert client.get(f"{BASE}/offline-keys").json() == {"keys": []}
    _configure_key(monkeypatch)
    _policy(monkeypatch, ListeningPolicy("FREE", 1200, 3, False, None))
    free = client.post(f"{BASE}/offline-lease")
    assert (free.status_code, free.json()["detail"]) == (403, listening.OFFLINE_LEASE_NOT_INCLUDED)
    _policy(monkeypatch, ListeningPolicy("PREMIUM", 3600, None, True, "2020-01-01T00:00:00Z"))
    ended = client.post(f"{BASE}/offline-lease")
    assert (ended.status_code, ended.json()["detail"]) == (
        409,
        listening.OFFLINE_LEASE_PERIOD_ENDED,
    )
    monkeypatch.setenv(KEY_ID_ENV, "bad id!")
    broken = client.get(f"{BASE}/offline-keys")
    assert (broken.status_code, broken.json()["detail"]) == (
        503,
        listening.OFFLINE_LEASE_UNAVAILABLE,
    )


def test_the_free_default_membership_is_refused(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without any paid record the real policy resolves Free and the lease is refused."""
    _configure_key(monkeypatch)
    refused = client.post(f"{BASE}/offline-lease")
    assert (refused.status_code, refused.json()["detail"]) == (
        403,
        listening.OFFLINE_LEASE_NOT_INCLUDED,
    )
