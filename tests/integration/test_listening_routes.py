# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Listening route tests
"""Listening admission via the real authenticated application and billing store."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import billing
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

BASE = "/api/v1/membership/listening"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
    with TestClient(create_app()) as c:
        c.headers["Authorization"] = f"Bearer {create_token('listener', _AUTH_SECRET)}"
        yield c


def test_allowance_retry_and_transport(client: TestClient) -> None:
    assert client.get(BASE).json()["usage"]["remaining"] == 3
    request = {"intent_id": "one", "source_key": "plan:focus", "duration_s": 1200}
    admitted = client.post(BASE + "/admissions", json=request)
    assert admitted.status_code == 200
    admission = admitted.json()["admission_id"]
    assert client.post(BASE + "/admissions", json=request).json() == admitted.json()
    assert client.get(BASE).json()["usage"]["used"] == 1
    for _ in range(2):
        assert client.post(f"{BASE}/admissions/{admission}/started").status_code == 200
    assert not client.post(f"{BASE}/admissions/{admission}/cancel").json()["cancelled"]
    for i in [2, 3]:
        assert (
            client.post(BASE + "/admissions", json={**request, "intent_id": str(i)}).status_code
            == 200
        )
    assert (
        client.post(BASE + "/admissions", json={**request, "intent_id": "four"}).status_code == 409
    )
    assert client.get(BASE).json()["usage"]["remaining"] == 0
    client.headers["Authorization"] = f"Bearer {create_token('other', _AUTH_SECRET)}"
    assert client.post(f"{BASE}/admissions/{admission}/started").status_code == 404
    assert client.get(BASE).json()["usage"]["remaining"] == 3


def test_cancel_before_start_and_request_validation(client: TestClient) -> None:
    body = {"intent_id": "i", "source_key": "plan:focus", "duration_s": 1200}
    a = client.post(BASE + "/admissions", json=body).json()["admission_id"]
    assert client.post(f"{BASE}/admissions/{a}/cancel").json()["cancelled"]
    assert client.get(BASE).json()["usage"]["used"] == 0
    assert client.post(f"{BASE}/admissions/{a}/started").status_code == 404
    for update in [{"duration_s": 0}, {"tier": "PRO"}, {"source_key": "stream:forged"}]:
        assert client.post(BASE + "/admissions", json={**body, **update}).status_code == 422
    assert client.post(BASE + "/admissions", json={**body, "duration_s": 1201}).status_code == 409
    client.headers.pop("Authorization")
    assert client.get(BASE).status_code == 401
    assert client.post(BASE + "/admissions", json=body).status_code == 401


@pytest.mark.parametrize("tier,limit", [("PREMIUM", 3600), ("PRO", 7200)])
def test_paid_duration_uses_billing_not_middleware(
    client: TestClient, tier: str, limit: int
) -> None:
    engine = billing._engine
    assert engine is not None
    checkout = engine.create_checkout_session("listener", tier)
    assert engine.complete_checkout(checkout.session_id) is not None
    status = client.get(BASE).json()
    assert status["policy"]["tier"] == tier
    assert status["usage"]["remaining"] is None
    for i in range(5):
        body = {"intent_id": str(i), "source_key": "plan:focus", "duration_s": limit}
        assert client.post(BASE + "/admissions", json=body).status_code == 200
    assert (
        client.post(BASE + "/admissions", json={**body, "duration_s": limit + 1}).status_code == 409
    )


def test_legacy_usage_and_billing_share_durable_admission(client: TestClient) -> None:
    legacy = "/api/v3/auth/session-usage"
    for used in range(4):
        current = client.get(BASE).json()
        old = client.get(legacy).json()
        assert old["used"] == current["usage"]["used"] == used
        assert old["remaining"] == current["usage"]["remaining"] == 3 - used
        assert old["resets_at"] == current["usage"]["resets_at"]
        assert old["allowed"] is (used < 3)
        assert client.get("/api/v1/billing/tier").json()["tier"] == current["policy"]["tier"]
        if used < 3:
            body = {"intent_id": str(used), "source_key": "plan:focus", "duration_s": 1200}
            response = client.post(BASE + "/admissions", json=body)
            assert response.status_code == 200
            admission = response.json()["admission_id"]
            assert client.post(f"{BASE}/admissions/{admission}/started").status_code == 200
    client.headers["Authorization"] = f"Bearer {create_token('other', _AUTH_SECRET)}"
    assert client.get(legacy).json()["used"] == 0


def test_personal_catalogues_and_paid_cancellation_agree(client: TestClient) -> None:
    canonical = client.get("/api/v1/membership/tiers").json()["tiers"]
    legacy = client.get("/api/v3/auth/tier-info").json()["tiers"]
    assert set(legacy) == {row["tier"] for row in canonical}
    for row in canonical:
        old = legacy[row["tier"]]
        assert old["price_chf_per_month"] == row["monthly"]
        assert old["max_sessions_per_week"] == row["limits"]["sessions_per_week"]
        assert old["max_duration_min"] == row["limits"]["max_duration_min"]
    engine = billing._engine
    assert engine is not None
    checkout = engine.create_checkout_session("listener", "PREMIUM")
    assert engine.complete_checkout(checkout.session_id) is not None
    assert engine.cancel_subscription("listener")
    assert client.get(BASE).json()["policy"]["tier"] == "PREMIUM"
    assert client.get("/api/v1/billing/tier").json() == {"tier": "PREMIUM"}
    old = client.get("/api/v3/auth/session-usage").json()
    assert (old["tier"], old["limit"], old["allowed"]) == ("premium", "unlimited", True)


def test_compat_partner_changes_do_not_grant_membership(client: TestClient) -> None:
    partner = client.post(
        "/api/v4/partners",
        json={"name": "Test partner", "email": "partner@example.test", "company": "Test"},
    )
    assert partner.status_code == 200
    partner_id = partner.json()["partner_id"]
    changed = client.patch(f"/api/v4/partners/{partner_id}/tier", params={"tier": "enterprise"})
    assert changed.status_code == 200
    assert client.get("/api/v1/billing/tier").json() == {"tier": "FREE"}
    assert client.get(BASE).json()["policy"]["tier"] == "FREE"
    assert client.get("/api/v3/auth/session-usage").json()["limit"] == 3
    tiers = client.get("/api/v3/developer/tiers").json()
    assert tiers["tier_scope"] == "legacy_developer_keys"
    assert tiers["grants_personal_membership"] is False


def test_enterprise_allowlist_agrees_across_projections(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fluctara.middleware import auth

    monkeypatch.setattr(auth, "_ENTERPRISE_IDS", frozenset({"listener"}))
    assert client.get(BASE).json()["policy"]["tier"] == "ENTERPRISE"
    assert client.get("/api/v1/billing/tier").json() == {"tier": "ENTERPRISE"}
    assert client.get("/api/v3/auth/session-usage").json()["tier"] == "enterprise"


@pytest.mark.parametrize(
    "tier,end,expected",
    [
        ("PRO", "2000-01-01T00:00:00Z", "FREE"),
        ("PRO", "2999-01-01T00:00:00Z", "PRO"),
        ("STARTER", "2999-01-01T00:00:00Z", None),
        ("PREMIUM", "invalid", None),
    ],
)
def test_persisted_expiry_and_ambiguous_rights_agree(
    client: TestClient, tier: str, end: str, expected: str | None
) -> None:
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
            asdict(Subscription("s", "listener", tier, current_period_end=end)),
            asdict(Invoice("i", "listener", "s", 1999)),
        )
    finally:
        store.close()
    responses = [
        client.get(path) for path in [BASE, "/api/v1/billing/tier", "/api/v3/auth/session-usage"]
    ]
    if expected is None:
        assert [r.status_code for r in responses] == [503, 503, 503]
    else:
        assert all(r.status_code == 200 for r in responses)
        assert responses[0].json()["policy"]["tier"] == expected
        assert responses[1].json()["tier"] == expected
        assert responses[2].json()["tier"] == expected.lower()


def test_provider_outage_is_consistent_and_does_not_break_compat_login(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    class Unavailable(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(503)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Unavailable)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("POLAR_ACCESS_TOKEN", "local-fixture")
    monkeypatch.setenv("POLAR_PRODUCT_PREMIUM_MONTHLY", "fixture-product")
    monkeypatch.setenv("POLAR_API_BASE", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
    try:
        for path in [BASE, "/api/v1/billing/tier", "/api/v3/auth/session-usage"]:
            assert client.get(path).status_code == 503
        registration = client.post(
            "/api/v3/auth/register",
            json={
                "username": "outage-user",
                "email": "outage@example.test",
                "password": "test-pass123",
            },
        )
        assert registration.status_code == 200
        login = client.post(
            "/api/v3/auth/login", json={"username": "outage-user", "password": "test-pass123"}
        )
        assert login.status_code == 200
        assert login.json()["user"]["tier"] is None
        assert login.json()["user"]["membership_verified"] is False
        token = login.json()["access_token"]
        me = client.get("/api/v3/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 200
        assert me.json()["tier"] is None
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
