# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Caller membership projection tests
"""Exercise caller-scoped catalogue decisions through the real application."""

from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import billing
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

BASE = "/api/v1/membership/access"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Open the application with isolated real billing persistence."""
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
    with TestClient(create_app()) as value:
        value.headers["Authorization"] = f"Bearer {create_token('listener', _AUTH_SECRET)}"
        yield value


@pytest.mark.parametrize("tier", ["FREE", "PREMIUM", "PRO"])
def test_caller_projection_tracks_real_checkout(client: TestClient, tier: str) -> None:
    """Catalogue decisions and direct queries share the effective paid tier."""
    engine = billing._engine
    assert engine is not None
    if tier != "FREE":
        checkout = engine.create_checkout_session("listener", tier)
        assert engine.complete_checkout(checkout.session_id) is not None
    response = client.get(BASE + "?tier=ENTERPRISE")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    result = response.json()
    assert result["schema_version"] == "membership-access.v1"
    assert result["user_id"] == "listener"
    assert result["tier"] == client.get("/api/v1/billing/tier").json()["tier"] == tier
    assert result["listening"] == client.get("/api/v1/membership/listening").json()["policy"]
    for feature, decision in result["features"].items():
        assert client.get(BASE + "/features/" + feature).json() == decision
    assert result["features"]["device_integration"]["eligible"] == (tier != "FREE")
    assert result["features"]["research_export"]["eligible"] == (tier == "PRO")
    client.headers["Authorization"] = f"Bearer {create_token('other', _AUTH_SECRET)}"
    assert client.get(BASE).json()["tier"] == "FREE"


def test_unknown_feature_and_guest_refused(client: TestClient) -> None:
    """Missing catalogue entries never inherit the legacy default allow."""
    assert client.get(BASE + "/features/unknown").status_code == 404
    client.headers.pop("Authorization")
    assert client.get(BASE).status_code == 401
    assert client.get(BASE + "/features/device_integration").status_code == 401


def test_cancellation_preserves_paid_period(client: TestClient) -> None:
    """Cancelling renewals does not hide rights during the paid period."""
    engine = billing._engine
    assert engine is not None
    checkout = engine.create_checkout_session("listener", "PRO")
    assert engine.complete_checkout(checkout.session_id) is not None
    assert engine.cancel_subscription("listener")
    assert client.get(BASE).json()["tier"] == "PRO"


@pytest.mark.parametrize("expiry,expected", [("2000-01-01T00:00:00Z", "FREE"), ("invalid", None)])
def test_expired_or_ambiguous_persistence(
    client: TestClient, expiry: str, expected: str | None
) -> None:
    """Read real persisted expiries, refusing ambiguous records rather than guessing."""
    from dataclasses import asdict

    from fluctara.billing.sqlite_store import SQLiteBillingStore
    from fluctara.billing.subscriptions import Invoice, Subscription
    from fluctara.config import billing_db_path

    engine = billing._engine
    assert engine is not None
    checkout = engine.create_checkout_session("listener", "PRO")
    store = SQLiteBillingStore(billing_db_path())
    try:
        assert store.complete_checkout(
            checkout.session_id,
            asdict(Subscription("s", "listener", "PRO", current_period_end=expiry)),
            asdict(Invoice("i", "listener", "s", 1999)),
        )
    finally:
        store.close()
    for path in [BASE, BASE + "/features/device_integration"]:
        response = client.get(path)
        if expected is None:
            assert response.status_code == 503
        elif path == BASE:
            assert response.json()["tier"] == expected
        else:
            assert response.json()["eligible"] is False


def test_enterprise_allowlist_uses_existing_server_owner(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The server allowlist, not a query tier, selects enterprise membership."""
    from fluctara.middleware import auth

    monkeypatch.setattr(auth, "_ENTERPRISE_IDS", frozenset({"listener"}))
    assert client.get(BASE).json()["tier"] == "ENTERPRISE"
    assert client.get(BASE + "/features/research_export").json()["eligible"] is True


def test_independent_grant_survives_provider_failure(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A grant survives provider outage, but a live revocation restores 503 refusal."""
    import sqlite3
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    from fluctara.platform import user_store_provider

    class Unavailable(BaseHTTPRequestHandler):
        """Loopback transport fault; no payment success is simulated."""

        def do_GET(self) -> None:
            """Return an unavailable upstream response."""
            self.send_response(503)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            """Keep synthetic request metadata out of the test report."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Unavailable)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "users.db"))
    monkeypatch.setenv("POLAR_ACCESS_TOKEN", "local-fixture")
    monkeypatch.setenv("POLAR_PRODUCT_PREMIUM_MONTHLY", "fixture-product")
    monkeypatch.setenv("POLAR_API_BASE", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", "grant@example.test")
    user_store_provider.reset_user_store()
    try:
        user = user_store_provider.get_user_store().create_user(
            "grant@example.test", "Grant", "test"
        )
        monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
        assert client.get(BASE).status_code == 503
        client.headers["Authorization"] = f"Bearer {create_token(user.id, _AUTH_SECRET)}"
        result = client.get(BASE).json()
        assert result["tier"] == "ENTERPRISE"
        assert result["listening"]["valid_until"] is None
        monkeypatch.delenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS")
        with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
            assert db.execute("DELETE FROM grants WHERE email = ?", (user.email,)).rowcount == 1
        assert client.get(BASE).status_code == 503
    finally:
        user_store_provider.reset_user_store()
        server.shutdown()
        server.server_close()
        thread.join(timeout=120)


def test_grant_requires_verified_account_email(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unverified address cannot claim a persisted grant through membership APIs."""
    import sqlite3

    from fluctara.platform import user_store_provider

    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "users.db"))
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", "grant@example.test")
    user_store_provider.reset_user_store()
    try:
        users = user_store_provider.get_user_store()
        claimant = users.create_user("grant@example.test", "Claimant", "test", email_verified=False)
        stranger = users.create_user("stranger@example.test", "Stranger", "test")
        monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
        client.headers["Authorization"] = f"Bearer {create_token(claimant.id, _AUTH_SECRET)}"
        assert client.get(BASE).json()["tier"] == "FREE"
        assert client.get("/api/v1/billing/tier").json()["tier"] == "FREE"

        assert users.mark_email_verified(claimant.id) is not None
        monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
        granted = client.get(BASE).json()
        assert granted["tier"] == "ENTERPRISE"
        assert granted["listening"]["valid_until"] is None
        client.headers["Authorization"] = f"Bearer {create_token(stranger.id, _AUTH_SECRET)}"
        assert client.get(BASE).json()["tier"] == "FREE"
        with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
            assert db.execute("SELECT COUNT(*) FROM subscriptions").fetchone() == (0,)
    finally:
        user_store_provider.reset_user_store()


def test_verified_lifetime_grant_does_not_confer_operator_role(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A granted caller needs a separate operator identity for deployment telemetry."""
    from fluctara.platform import user_store_provider

    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "users.db"))
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", "owner@example.test")
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "existing-operator")
    user_store_provider.reset_user_store()
    try:
        owner = user_store_provider.get_user_store().create_user(
            "owner@example.test", "Owner", "test", email_verified=True
        )
        monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
        client.headers["Authorization"] = f"Bearer {create_token(owner.id, _AUTH_SECRET)}"
        assert client.get(BASE).json()["tier"] == "ENTERPRISE"
        assert client.get("/api/v2/monitoring/metrics").status_code == 403

        monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", f"existing-operator,{owner.id}")
        assert client.get(BASE).json()["tier"] == "ENTERPRISE"
        assert client.get("/api/v2/monitoring/metrics").status_code == 501

        monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "existing-operator")
        assert client.get(BASE).json()["tier"] == "ENTERPRISE"
        assert client.get("/api/v2/monitoring/metrics").status_code == 403
    finally:
        user_store_provider.reset_user_store()


def test_persisted_grant_revocation_reaches_running_membership_api(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deleting an operator grant removes rights without waiting for a worker restart."""
    import sqlite3

    from fluctara.platform import user_store_provider

    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "users.db"))
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", "grant@example.test")
    user_store_provider.reset_user_store()
    try:
        user = user_store_provider.get_user_store().create_user(
            "grant@example.test", "Grant", "test"
        )
        monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
        assert billing._engine is not None and billing._engine.granted_access_count == 1
        client.headers["Authorization"] = f"Bearer {create_token(user.id, _AUTH_SECRET)}"
        assert client.get(BASE).json()["tier"] == "ENTERPRISE"
        monkeypatch.delenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS")
        with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
            assert db.execute("DELETE FROM grants WHERE email = ?", (user.email,)).rowcount == 1
            assert db.execute("SELECT COUNT(*) FROM subscriptions").fetchone() == (0,)
        assert billing._engine.granted_access_count == 0
        assert client.get(BASE).json()["tier"] == "FREE"
        assert client.get("/api/v1/billing/tier").json()["tier"] == "FREE"
        monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
        assert client.get(BASE).json()["tier"] == "FREE"
    finally:
        user_store_provider.reset_user_store()


def test_expired_persisted_grant_does_not_supply_membership(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stored but expired grant stays visible for audit, not entitlement."""
    from fluctara.platform import user_store_provider

    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "users.db"))
    monkeypatch.setenv(
        "FLUCTARA_BILLING_GRANTED_ACCESS",
        '{"grant@example.test":{"tier":"ENTERPRISE","expires_at":"2000-01-01T00:00:00Z"}}',
    )
    user_store_provider.reset_user_store()
    try:
        user = user_store_provider.get_user_store().create_user(
            "grant@example.test", "Grant", "test"
        )
        monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
        assert billing._engine is not None and billing._engine.granted_access_count == 1
        client.headers["Authorization"] = f"Bearer {create_token(user.id, _AUTH_SECRET)}"
        assert client.get(BASE).json()["tier"] == "FREE"
    finally:
        user_store_provider.reset_user_store()


def test_invalid_configured_expiry_cannot_create_lifetime_membership(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A malformed explicit expiry must not become an indefinite operator grant."""
    import sqlite3

    from fluctara.platform import user_store_provider

    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "users.db"))
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", "grant@example.test")
    monkeypatch.setenv(
        "FLUCTARA_BILLING_GRANTED_ACCESS",
        '{"grant@example.test":{"tier":"ENTERPRISE","expires_at":12345}}',
    )
    user_store_provider.reset_user_store()
    try:
        user = user_store_provider.get_user_store().create_user(
            "grant@example.test", "Grant", "test"
        )
        monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
        client.headers["Authorization"] = f"Bearer {create_token(user.id, _AUTH_SECRET)}"
        assert client.get(BASE).json()["tier"] == "FREE"
        assert client.get("/api/v1/billing/tier").json()["tier"] == "FREE"
        with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
            assert db.execute("SELECT COUNT(*) FROM grants").fetchone() == (0,)
    finally:
        user_store_provider.reset_user_store()


def test_corrupt_persisted_expiry_cannot_create_lifetime_membership(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A malformed stored expiry is withheld by both public membership views."""
    import sqlite3

    from fluctara.platform import user_store_provider

    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "users.db"))
    monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", "grant@example.test")
    user_store_provider.reset_user_store()
    try:
        user = user_store_provider.get_user_store().create_user(
            "grant@example.test", "Grant", "test"
        )
        monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
        client.headers["Authorization"] = f"Bearer {create_token(user.id, _AUTH_SECRET)}"
        assert client.get(BASE).json()["tier"] == "ENTERPRISE"
        with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
            assert (
                db.execute(
                    "UPDATE grants SET expires_at = ? WHERE email = ?",
                    (b"invalid", user.email),
                ).rowcount
                == 1
            )
        assert client.get(BASE).json()["tier"] == "FREE"
        assert client.get("/api/v1/billing/tier").json()["tier"] == "FREE"
        with closing(sqlite3.connect(tmp_path / "billing.db")) as db, db:
            assert db.execute(
                "SELECT expires_at FROM grants WHERE email = ?", (user.email,)
            ).fetchone() == (b"invalid",)
            assert db.execute("SELECT COUNT(*) FROM subscriptions").fetchone() == (0,)
    finally:
        user_store_provider.reset_user_store()
