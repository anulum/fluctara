# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Render capacity against provider lifecycle events
"""Deliver signed Polar lifecycle events while a paid render waits in the queue.

The provider is a loopback HTTP server that speaks the customer-state contract the
production adapter reads, so entitlement travels through the real adapter. Events
arrive through the real webhook route with genuine standard-webhooks signatures,
duplicated and out of order, and are processed by the real notification flow.
This is not a provider sandbox receipt; that remains a separate qualification.
"""

import base64
import hashlib
import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import Any

import pytest
from fastapi.testclient import TestClient
from standardwebhooks import Webhook

from fluctara.api.v1 import billing
from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger
from fluctara.billing.resource_workers import resource_worker_guard
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.mail import provider as mail_provider
from fluctara.platform import user_store_provider
from fluctara.platform.auth import create_token
from fluctara.server import create_app

KEY = "synthetic-provider-events-key"
SECRET = "synthetic-provider-events-auth-secret-with-entropy"
WEBHOOK_SECRET = "whsec_" + base64.b64encode(b"synthetic-polar-webhook-signing-key").decode()
PREMIUM_PRODUCT = "synthetic-premium-monthly"
BODY = {"duration_s": 0.1, "sample_rate": 8000}


@dataclass
class CustomerState:
    """Customer state the loopback provider returns to the production adapter."""

    subscriptions: list[dict[str, Any]] = field(default_factory=list)


def _active_premium(subscription_id: str) -> dict[str, Any]:
    """Return one active subscription on the configured premium product."""
    return {
        "id": subscription_id,
        "product_id": PREMIUM_PRODUCT,
        "status": "active",
        "current_period_start": "2026-09-01T00:00:00+00:00",
        "current_period_end": "2099-10-01T00:00:00+00:00",
        "created_at": "2026-09-01T00:00:00+00:00",
    }


@dataclass
class Provider:
    """Running loopback provider, the registered account and its storage."""

    state: CustomerState
    user_id: str
    email: str
    billing_db: Path
    mail_db: Path


@pytest.fixture
def provider(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Provider]:
    """Serve customer state over loopback HTTP and configure Polar mode against it."""
    state = CustomerState()

    class CustomerStateHandler(BaseHTTPRequestHandler):
        """Answer the customer-state request with the current synthetic state."""

        def do_GET(self) -> None:
            """Return the active subscriptions of the only known customer."""
            body = json.dumps(
                {"id": "synthetic-customer", "active_subscriptions": state.subscriptions}
            )
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, format: str, *args: object) -> None:
            """Keep synthetic authorisation headers out of test output."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), CustomerStateHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    billing_db, mail_db = tmp_path / "billing.db", tmp_path / "mail.db"
    for name, value in {
        "FLUCTARA_BILLING_DB_PATH": str(billing_db),
        "FLUCTARA_AUTH_DB_PATH": str(tmp_path / "auth.db"),
        "FLUCTARA_MAIL_DB_PATH": str(mail_db),
        "FLUCTARA_PHI_ENCRYPTION_KEY": KEY,
        "FLUCTARA_AUTH_SECRET": SECRET,
        "FLUCTARA_AUDIO_RENDER_WORKERS": "1",
        "FLUCTARA_AUDIO_RENDER_WAIT_SECONDS": "0",
        "POLAR_ACCESS_TOKEN": "synthetic-local-provider",
        "POLAR_PRODUCT_PREMIUM_MONTHLY": PREMIUM_PRODUCT,
        "POLAR_API_BASE": f"http://127.0.0.1:{server.server_port}",
        "POLAR_WEBHOOK_SECRET": WEBHOOK_SECRET,
    }.items():
        monkeypatch.setenv(name, value)
    for name in (
        "STRIPE_SECRET_KEY",
        "FLUCTARA_BILLING_GRANTED_ACCESS",
        "FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(mail_provider, "_store", None)
    monkeypatch.setattr(mail_provider, "_service", None)
    user_store_provider.reset_user_store()
    user = user_store_provider.get_user_store().create_user(
        "provider-member@example.test", "Member", "synthetic-password"
    )
    monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
    try:
        yield Provider(state, user.id, user.email, billing_db, mail_db)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=120)
        user_store_provider.reset_user_store()


def _event(
    provider: Provider, event_type: str, subscription_id: str, status: str
) -> dict[str, Any]:
    """Build a Polar subscription event for the account."""
    return {
        "type": event_type,
        "timestamp": "2026-09-13T12:00:00Z",
        "data": {
            "id": subscription_id,
            "status": status,
            "product_id": PREMIUM_PRODUCT,
            "current_period_start": "2026-09-01T00:00:00+00:00",
            "current_period_end": "2099-10-01T00:00:00+00:00",
            "created_at": "2026-09-01T00:00:00+00:00",
            "metadata": {"user_id": provider.user_id, "tier": "PREMIUM", "interval": "monthly"},
        },
    }


def _deliver(client: TestClient, event: dict[str, Any], delivery_id: str) -> dict[str, Any]:
    """Send one event through the webhook route with a genuine standard-webhooks signature."""
    payload = json.dumps(event)
    timestamp = datetime.now(UTC)
    signature = Webhook(WEBHOOK_SECRET).sign(delivery_id, timestamp, payload)
    response = client.post(
        "/api/v1/billing/webhook",
        content=payload,
        headers={
            "webhook-id": delivery_id,
            "webhook-timestamp": str(int(timestamp.timestamp())),
            "webhook-signature": signature,
            "Content-Type": "application/json",
        },
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


def _consume(provider: Provider, count: int) -> None:
    """Consume units of the current window through the real ledger reservation path."""
    ledger = ResourceLedger(str(provider.billing_db))
    try:
        now = int(time.time())
        start, end = ledger.technical_window(provider.user_id, now=now)
        for index in range(count):
            ledger.reserve(
                ResourceIntent(
                    provider.user_id,
                    f"earlier-{index}",
                    "audio_generations",
                    hashlib.sha256(f"earlier-{index}".encode()).hexdigest(),
                    "technical-capacity.v1",
                    "PREMIUM",
                    start,
                    end,
                    500,
                ),
                now=now,
            )
    finally:
        ledger.close()


def _render(client: TestClient, intent: str) -> int:
    """Request one native render and return its HTTP status."""
    response = client.post("/api/v1/audio/noise", json=BODY, headers={"Idempotency-Key": intent})
    return int(response.status_code)


def test_duplicate_and_stale_events_never_override_provider_state_or_queued_work(
    provider: Provider,
) -> None:
    """Rights follow live provider state; duplicated or stale events change nothing else.

    A paid render is queued while the account is premium. The provider then reports
    no subscription, a cancellation event arrives twice and an older activation
    arrives afterwards. New work above the Free limit is refused, the queued render
    still completes and stays retrievable, the ended notice is queued once,
    and a later renewal at the provider restores admission without any event.
    """
    provider.state.subscriptions = [_active_premium("polar-sub-1")]
    _consume(provider, 150)
    token = create_token(provider.user_id, SECRET)
    with (
        resource_worker_guard(str(provider.billing_db), exclusive=True),
        TestClient(create_app()) as client,
    ):
        client.headers["Authorization"] = f"Bearer {token}"
        queued = client.post(
            "/api/v1/audio/noise", json=BODY, headers={"Idempotency-Key": "paid-queued"}
        )
        assert queued.status_code == 202 and queued.json()["state"] == "queued"
        operation_id = queued.headers["x-fluctara-operation-id"]

        provider.state.subscriptions = []
        cancelled = _event(provider, "subscription.canceled", "polar-sub-1", "canceled")
        assert _deliver(client, cancelled, "msg-cancel")["action"] == "subscription_ended_notified"
        assert _deliver(client, cancelled, "msg-cancel")["ok"] is True
        stale = _event(provider, "subscription.active", "polar-sub-1", "active")
        _deliver(client, stale, "msg-stale-active")

        assert _render(client, "after-cancellation") == 429
        usage = client.get("/api/v1/audio/usage").json()
        assert (usage["tier"], usage["limit"], usage["reserved"]) == ("FREE", 100, 151)

    with TestClient(create_app()) as client:
        client.headers["Authorization"] = f"Bearer {token}"
        deadline = time.monotonic() + 120
        while client.get(f"/api/v1/audio/operations/{operation_id}").json()["state"] != "completed":
            assert time.monotonic() < deadline, "queued paid render did not complete"
            time.sleep(0.2)
        assert client.get(f"/api/v1/audio/operations/{operation_id}/result").status_code == 200

        provider.state.subscriptions = [_active_premium("polar-sub-2")]
        assert _render(client, "after-renewal") in {200, 202}
        assert client.get("/api/v1/audio/usage").json()["tier"] == "PREMIUM"

    with closing(sqlite3.connect(provider.mail_db)) as db, db:
        notices = db.execute(
            "SELECT template_key, COUNT(*) FROM mail_outbox "
            "GROUP BY template_key ORDER BY template_key"
        ).fetchall()
    assert ("billing.subscription_ended", 1) in notices
    with closing(sqlite3.connect(provider.billing_db)) as db, db:
        assert db.execute("SELECT COUNT(*) FROM subscriptions").fetchone() == (0,)
