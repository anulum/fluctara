# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Render capacity across membership and window changes
"""Admit real audio renders while membership rights and the capacity window change.

Every request goes through the real application, signed authentication, the
billing engine's actual subscription and grant resolution, the resource ledger
and the native noise generator. Consumed capacity is seeded through the same
``ResourceLedger.reserve`` path the API uses; the only clock control is waiting
for a real window boundary.
"""

import hashlib
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1 import billing
from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger
from fluctara.billing.resource_workers import resource_worker_guard
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.platform import user_store_provider
from fluctara.platform.auth import create_token
from fluctara.server import create_app

KEY = "synthetic-capacity-membership-key"
SECRET = "synthetic-capacity-membership-auth-secret-with-entropy"
BODY = {"duration_s": 0.1, "sample_rate": 8000}


@dataclass
class Account:
    """An isolated account and application retained across actual lifespan restarts.

    Attributes
    ----------
    user_id : str
        Registered account identity used by authenticated requests.
    email : str
        Verified fixture address used by membership grants.
    billing_db : Path
        Durable subscription, queue and result custody for this case.
    application : FastAPI
        Fully registered application whose stores are disposed and reopened
        by each TestClient lifespan without rebuilding its unchanged routes.
    """

    user_id: str
    email: str
    billing_db: Path
    application: FastAPI


@pytest.fixture
def account(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Account]:
    """Register one account with isolated billing, auth and encrypted result storage."""
    billing_db = tmp_path / "billing.db"
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(billing_db))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", KEY)
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", SECRET)
    monkeypatch.setenv("FLUCTARA_AUDIO_RENDER_WORKERS", "1")
    monkeypatch.setenv("FLUCTARA_AUDIO_RENDER_WAIT_SECONDS", "10")
    for name in (
        "POLAR_ACCESS_TOKEN",
        "STRIPE_SECRET_KEY",
        "FLUCTARA_BILLING_GRANTED_ACCESS",
        "FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS",
    ):
        monkeypatch.delenv(name, raising=False)
    user_store_provider.reset_user_store()
    user = user_store_provider.get_user_store().create_user(
        "capacity-member@example.test", "Member", "synthetic-password"
    )
    monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
    yield Account(user.id, user.email, billing_db, create_app())
    user_store_provider.reset_user_store()


def _client(account: Account) -> TestClient:
    """Open a new application lifespan with a signed session for the account."""
    client = TestClient(account.application)
    client.headers["Authorization"] = f"Bearer {create_token(account.user_id, SECRET)}"
    return client


def _consume(account: Account, tier: str, limit: int, count: int, *, now: int) -> tuple[int, int]:
    """Consume ``count`` units in the account's current window through the real ledger."""
    ledger = ResourceLedger(str(account.billing_db))
    try:
        start, end = ledger.technical_window(account.user_id, now=now)
        for index in range(count):
            ledger.reserve(
                ResourceIntent(
                    account.user_id,
                    f"earlier-{start}-{index}",
                    "audio_generations",
                    hashlib.sha256(f"earlier-{index}".encode()).hexdigest(),
                    "technical-capacity.v1",
                    tier,
                    start,
                    end,
                    limit,
                ),
                now=now,
            )
        return start, end
    finally:
        ledger.close()


def _subscribe(account: Account, tier: str) -> None:
    """Complete a local checkout for the account through the billing engine."""
    engine = billing._engine
    assert engine is not None
    checkout = engine.create_checkout_session(account.user_id, tier)
    assert engine.complete_checkout(checkout.session_id) is not None


def _render(client: TestClient, intent: str) -> tuple[int, dict[str, str]]:
    """Request one native noise render and return its status and headers."""
    response = client.post("/api/v1/audio/noise", json=BODY, headers={"Idempotency-Key": intent})
    return response.status_code, dict(response.headers)


def test_window_rollover_admits_again_and_keeps_earlier_receipts(account: Account) -> None:
    """An exhausted window refuses with Retry-After until its real end, then admits afresh.

    Give the 100 durable reservations a preparation interval before probing the
    final eight seconds. The server decides against its own real clock.
    """
    with _client(account) as client:
        anchor = int(time.time()) - 86_400 + 20
        start, end = _consume(account, "FREE", 100, 100, now=anchor)
        assert (start, end) == (anchor, anchor + 86_400)
        seeded_at = time.time()
        deadline = time.monotonic() + 120
        while time.time() < end - 8:
            assert time.monotonic() < deadline, "pre-boundary interval was not reached"
            time.sleep(0.2)
        requested_at = int(time.time())
        assert requested_at < end, (seeded_at, requested_at, end)
        status, headers = _render(client, "at-limit")
        responded_at = int(time.time())
        assert status == 429, (seeded_at, requested_at, responded_at, end)
        retry_after = int(headers["retry-after"])
        assert 1 <= retry_after <= 8
        assert requested_at <= end - retry_after <= responded_at
        usage = client.get("/api/v1/audio/usage").json()
        assert (usage["window_start"], usage["resets_at"], usage["remaining"]) == (start, end, 0)
        while time.time() < end:
            assert time.monotonic() < deadline, "window end was not reached"
            time.sleep(0.2)
        status, _ = _render(client, "after-rollover")
        assert status == 200
        usage = client.get("/api/v1/audio/usage").json()
        assert usage["window_start"] >= end
        assert (usage["completed"], usage["reserved"], usage["remaining"]) == (1, 0, 99)
        receipts = client.get("/api/v1/audio/operations", params={"limit": 100}).json()
        assert len(receipts["operations"]) == 100 and receipts["next_cursor"] is not None
    with closing(sqlite3.connect(account.billing_db)) as db, db:
        assert db.execute("SELECT COUNT(*) FROM resource_operations").fetchone() == (101,)


def test_upgrade_mid_window_raises_the_limit_without_forgetting_used_units(
    account: Account,
) -> None:
    """A paid upgrade applies at once to the same window; consumed units still count."""
    _consume(account, "FREE", 100, 100, now=int(time.time()))
    with _client(account) as client:
        assert _render(client, "before-upgrade")[0] == 429
        _subscribe(account, "PREMIUM")
        assert _render(client, "after-upgrade")[0] == 200
        usage = client.get("/api/v1/audio/usage").json()
        assert (usage["tier"], usage["limit"]) == ("PREMIUM", 500)
        assert (usage["reserved"], usage["completed"], usage["remaining"]) == (100, 1, 399)
        assert _render(client, "before-upgrade")[0] == 200


def test_rights_lapsing_while_work_is_queued_refuse_new_work_but_settle_the_queue(
    account: Account,
) -> None:
    """Expiry mid-window stops new admissions above the lower limit; queued work still completes.

    The stored period end is moved into the past, which is exactly what an elapsed
    local billing period looks like to the membership policy.
    """
    _subscribe(account, "PREMIUM")
    _consume(account, "PREMIUM", 500, 150, now=int(time.time()))
    with resource_worker_guard(str(account.billing_db), exclusive=True), _client(account) as client:
        client_wait = client.post(
            "/api/v1/audio/noise",
            json=BODY,
            headers={"Idempotency-Key": "queued-before-expiry"},
        )
        assert client_wait.status_code == 202
        operation_id = client_wait.headers["x-fluctara-operation-id"]
        with closing(sqlite3.connect(account.billing_db)) as db, db:
            db.execute(
                "UPDATE subscriptions SET current_period_end=?",
                ("2000-01-01T00:00:00+00:00",),
            )
        status, _ = _render(client, "after-expiry")
        assert status == 429
        usage = client.get("/api/v1/audio/usage").json()
        assert (usage["tier"], usage["limit"], usage["remaining"]) == ("FREE", 100, 0)
    assert not hasattr(account.application.state, "resource_stores")
    with _client(account) as client:
        deadline = time.monotonic() + 120
        while client.get(f"/api/v1/audio/operations/{operation_id}").json()["state"] != "completed":
            assert time.monotonic() < deadline, "queued work did not complete"
            time.sleep(0.2)
        result = client.get(f"/api/v1/audio/operations/{operation_id}/result")
        assert result.status_code == 200 and result.content.startswith(b"RIFF")
        usage = client.get("/api/v1/audio/usage").json()
        assert (usage["reserved"], usage["completed"], usage["remaining"]) == (150, 1, 0)
        assert _render(client, "still-refused")[0] == 429


class _ProviderOutage(BaseHTTPRequestHandler):
    """Answer every subscription lookup with a provider outage."""

    def do_GET(self) -> None:
        """Return HTTP 503 through the real provider adapter boundary."""
        self.send_response(503)
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        """Keep fixture access logs out of test output."""


@pytest.mark.parametrize("granted", [True, False])
def test_provider_outage_admits_only_on_an_independent_grant(
    account: Account, monkeypatch: pytest.MonkeyPatch, granted: bool
) -> None:
    """With payment unverifiable, a valid grant still admits; without one nothing is reserved."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ProviderOutage)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setenv("POLAR_ACCESS_TOKEN", "synthetic-local-provider")
        monkeypatch.setenv("POLAR_PRODUCT_PREMIUM_MONTHLY", "synthetic-product")
        monkeypatch.setenv("POLAR_API_BASE", f"http://127.0.0.1:{server.server_port}")
        if granted:
            monkeypatch.setenv("FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS", account.email)
        monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
        _consume(account, "ENTERPRISE", 10_000, 600, now=int(time.time()))
        with _client(account) as client:
            response = client.post(
                "/api/v1/audio/noise", json=BODY, headers={"Idempotency-Key": "during-outage"}
            )
            if granted:
                assert response.status_code == 200, response.text
                assert client.get("/api/v1/audio/usage").json()["tier"] == "ENTERPRISE"
            else:
                assert response.status_code == 503, response.text
                assert response.json() == {
                    "detail": "Membership could not be verified; retry without starting audio"
                }
                # The capability projection relays the same refusal, never cached.
                projection = client.get("/api/v1/membership/capabilities")
                assert (projection.status_code, projection.json()) == (
                    503,
                    {"detail": "Membership could not be verified; retry without starting audio"},
                )
                assert projection.headers["cache-control"] == "no-store"
        with closing(sqlite3.connect(account.billing_db)) as db, db:
            expected = 601 if granted else 600
            assert db.execute("SELECT COUNT(*) FROM resource_operations").fetchone() == (expected,)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=120)
