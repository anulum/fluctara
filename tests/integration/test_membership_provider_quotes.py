# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Membership checkout quotes over real provider HTTP.
"""Incomplete provider quotes never become persisted or customer-visible prices."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import billing
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.config import billing_db_path
from tests.integration.test_checkout_admission import BASE
from tests.integration.test_checkout_admission import client as client

NO_MEMBERSHIP = b'{"active_subscriptions": []}'


@contextmanager
def _provider(
    payload: bytes,
    *,
    state: bytes | None = None,
    waiting: tuple[Event, Event, Event] | None = None,
) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    """Answer every request with ``payload``, or a question about the customer with ``state``."""
    requests: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self._respond()

        def do_GET(self) -> None:
            requests.append({"path": self.path})
            self._respond(payload if state is None else state)

        def _respond(self, answer: bytes = payload) -> None:
            if waiting is not None:
                entered, release, replied = waiting
                entered.set()
                release.wait(timeout=120)
                replied.set()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=120)
        assert not thread.is_alive()


def _configure(monkeypatch: pytest.MonkeyPatch, base: str) -> None:
    monkeypatch.setenv("POLAR_ACCESS_TOKEN", "local-provider-test")
    monkeypatch.setenv("POLAR_PRODUCT_PREMIUM_MONTHLY", "test-premium")
    monkeypatch.setenv("POLAR_API_BASE", base)
    monkeypatch.setattr(billing, "_engine", SubscriptionBilling())


@pytest.mark.parametrize(
    "payload",
    [
        json.dumps(quote).encode()
        for quote in [
            {"url": "https://buy.polar.sh/session", "currency": "chf"},
            {"url": "https://buy.polar.sh/session", "amount": 999},
            {"url": "https://buy.polar.sh/session", "amount": True, "currency": "chf"},
            {"url": "https://buy.polar.sh/session", "amount": -1, "currency": "chf"},
            {"url": "https://buy.polar.sh/session", "amount": 9.99, "currency": "chf"},
            {"url": "https://buy.polar.sh/session", "amount": "999", "currency": "chf"},
            {"url": "https://buy.polar.sh/session", "amount": 999, "currency": None},
            {"url": "https://buy.polar.sh/session", "amount": 999, "currency": ""},
            {"url": "https://buy.polar.sh/session", "amount": 999, "currency": "ch "},
            {"url": "https://buy.polar.sh/session", "amount": 999, "currency": "ch1"},
            {"url": "https://buy.polar.sh/session", "amount": 999, "currency": "cħf"},
            [],
            None,
        ]
    ]
    + [b"upstream unavailable"],
)
def test_malformed_provider_quote_is_unavailable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, payload: bytes
) -> None:
    with _provider(payload, state=NO_MEMBERSHIP) as (base, requests):
        _configure(monkeypatch, base)
        response = client.post(BASE + "/checkout/session", json={"tier": "PREMIUM"})
    assert response.status_code == 503
    assert "url" not in response.json()
    assert [request.get("products") for request in requests] == [None, ["test-premium"]]
    with closing(sqlite3.connect(billing_db_path())) as connection, connection:
        assert connection.execute("SELECT COUNT(*) FROM checkout_sessions").fetchone() == (0,)
        assert connection.execute("SELECT COUNT(*) FROM subscriptions").fetchone() == (0,)


@pytest.mark.parametrize("amount,currency", [(0, "chf"), (1499, "CHF"), (19900, "chf")])
def test_explicit_provider_quote_is_preserved_without_activating_membership(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, amount: int, currency: str
) -> None:
    payload = {"url": "https://buy.polar.sh/session", "amount": amount, "currency": currency}
    with _provider(json.dumps(payload).encode(), state=NO_MEMBERSHIP) as (base, requests):
        _configure(monkeypatch, base)
        response = client.post(BASE + "/checkout/session", json={"tier": "PREMIUM"})
    assert response.status_code == 200
    checkout = response.json()
    assert checkout["amount_cents"] == amount
    assert checkout["currency"] == currency.lower()
    assert checkout["url"] == payload["url"]
    assert len(requests) == 2
    engine = billing._engine
    assert engine is not None
    stored = engine.get_checkout_session(checkout["session_id"])
    assert stored is not None
    assert stored["amount_cents"] == amount
    assert stored["currency"] == currency.lower()
    assert stored["status"] == "pending"
    with closing(sqlite3.connect(billing_db_path())) as connection, connection:
        assert connection.execute("SELECT COUNT(*) FROM subscriptions").fetchone() == (0,)


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/checkout/session"),
        ("GET", "/subscription"),
        ("GET", "/tier"),
        ("POST", "/subscription/cancel"),
    ],
)
def test_slow_provider_does_not_block_health(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, method: str, path: str
) -> None:
    entered, release, replied = Event(), Event(), Event()
    payload = {
        "url": "https://buy.polar.sh/session",
        "amount": 999,
        "currency": "chf",
        "active_subscriptions": [],
    }
    responses: list[int] = []

    def request_membership() -> None:
        response = client.request(method, BASE + path, json={"tier": "PREMIUM"})
        responses.append(response.status_code)

    with _provider(json.dumps(payload).encode(), waiting=(entered, release, replied)) as (
        base,
        requests,
    ):
        _configure(monkeypatch, base)
        worker = Thread(target=request_membership)
        worker.start()
        try:
            assert entered.wait(timeout=120), "Billing did not reach the provider"
            health = client.get("/health")
            assert health.status_code == 200
            assert not replied.is_set(), "Health waited for the payment provider"
        finally:
            release.set()
            worker.join(timeout=120)
        assert not worker.is_alive()
    assert requests
    assert responses == [200]
