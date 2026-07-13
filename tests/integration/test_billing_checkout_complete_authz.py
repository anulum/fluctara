# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Billing Checkout-Completion Owner-Scoping Tests
"""Cross-tenant authorisation for POST /api/v1/billing/checkout/complete/{id} (R86).

`create_checkout_session` stamps the caller's `user_id` on the checkout session,
but `complete_checkout` resolved the client-supplied `session_id` alone with no
caller binding: a foreign bearer token could finalise another account's pending
checkout — activating that user's subscription, reading its tier/status back and
triggering its confirmation mail (BOLA + cross-user write).

Completion is now bound to the caller: another account's checkout session is
indistinguishable from a missing or already-completed one (same 404, no existence
oracle); the owner keeps full completion; anonymous callers get 401. Provider
webhooks still complete unscoped through the engine.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import billing as billing_mod
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_ALICE = {"Authorization": f"Bearer {create_token('alice', _AUTH_SECRET)}"}
_BOB = {"Authorization": f"Bearer {create_token('bob', _AUTH_SECRET)}"}

_SESSION = "/api/v1/billing/checkout/session"
_COMPLETE = "/api/v1/billing/checkout/complete"


@pytest.fixture(scope="module")
def api() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def _isolated_billing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """Give each test a fresh demo SubscriptionBilling on an isolated SQLite file."""
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    billing_mod._engine = SubscriptionBilling()
    yield
    billing_mod._engine = None


def _new_session(api: TestClient, headers: dict[str, str], tier: str = "PRO") -> str:
    r = api.post(_SESSION, headers=headers, json={"tier": tier, "interval": "monthly"})
    assert r.status_code == 200, r.text
    return str(r.json()["session_id"])


class TestCheckoutCompletionAuthz:
    def test_foreign_complete_is_404_like_missing(self, api: TestClient) -> None:
        sid = _new_session(api, _ALICE)
        foreign = api.post(f"{_COMPLETE}/{sid}", headers=_BOB)
        missing = api.post(f"{_COMPLETE}/does-not-exist", headers=_BOB)
        assert foreign.status_code == 404
        # A foreign session folds into the identical body a missing one returns.
        assert foreign.json() == missing.json()

    def test_foreign_complete_does_not_activate_owner_subscription(self, api: TestClient) -> None:
        sid = _new_session(api, _ALICE)
        assert api.post(f"{_COMPLETE}/{sid}", headers=_BOB).status_code == 404
        # Alice's subscription must remain unactivated by Bob's attempt.
        sub = api.get("/api/v1/billing/subscription", headers=_ALICE)
        assert sub.status_code == 200
        assert sub.json()["status"] == "none"
        # Bob gains nothing either.
        bob_sub = api.get("/api/v1/billing/subscription", headers=_BOB)
        assert bob_sub.json()["status"] == "none"
        # The session is still pending, so the owner can still complete it.
        assert api.post(f"{_COMPLETE}/{sid}", headers=_ALICE).status_code == 200

    def test_owner_completes_own_checkout(self, api: TestClient) -> None:
        sid = _new_session(api, _ALICE)
        r = api.post(f"{_COMPLETE}/{sid}", headers=_ALICE)
        assert r.status_code == 200
        body = r.json()
        assert body["tier"] == "PRO"
        assert body["status"] == "active"
        assert api.get("/api/v1/billing/subscription", headers=_ALICE).json()["tier"] == "PRO"

    def test_two_owners_are_isolated(self, api: TestClient) -> None:
        alice_sid = _new_session(api, _ALICE, tier="PRO")
        bob_sid = _new_session(api, _BOB, tier="PREMIUM")
        # Neither can drive the other's checkout.
        assert api.post(f"{_COMPLETE}/{alice_sid}", headers=_BOB).status_code == 404
        assert api.post(f"{_COMPLETE}/{bob_sid}", headers=_ALICE).status_code == 404
        # Each still completes their own.
        assert api.post(f"{_COMPLETE}/{alice_sid}", headers=_ALICE).status_code == 200
        assert api.post(f"{_COMPLETE}/{bob_sid}", headers=_BOB).status_code == 200

    def test_anon_is_401(self, api: TestClient) -> None:
        sid = _new_session(api, _ALICE)
        assert api.post(f"{_COMPLETE}/{sid}").status_code == 401


class TestCompleteCheckoutOwnerGuard:
    """Service-level guard: the engine folds a foreign owner into the same
    not-found a missing session returns, while the unscoped path is unchanged."""

    def _pending(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> tuple[SubscriptionBilling, str]:
        monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "svc.db"))
        engine = SubscriptionBilling()
        session = engine.create_checkout_session("alice", "PRO", "monthly")
        return engine, session.session_id

    def test_foreign_owner_returns_none(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        engine, sid = self._pending(monkeypatch, tmp_path)
        assert engine.complete_checkout(sid, owner="bob") is None
        # The session stays pending, so the true owner can still complete it.
        sub = engine.complete_checkout(sid, owner="alice")
        assert sub is not None
        assert sub.user_id == "alice"

    def test_unscoped_path_completes(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        # owner=None is the provider-webhook / internal path — unchanged behaviour.
        engine, sid = self._pending(monkeypatch, tmp_path)
        sub = engine.complete_checkout(sid)
        assert sub is not None
        assert sub.user_id == "alice"

    def test_missing_session_returns_none(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "svc.db"))
        engine = SubscriptionBilling()
        assert engine.complete_checkout("nope", owner="alice") is None
