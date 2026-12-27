# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Membership answers cached and kept through a provider outage.
"""Polar's membership answer is reused briefly and kept through an outage.

A real local HTTP server stands in for Polar, and stopping it is the outage. A cached
subscription is served while its paid period lasts; anything else fails closed, so an
outage never grants access that Polar did not confirm. A verified webhook or a
cancellation drops the cached answer.
"""

from __future__ import annotations

import base64
import json
import math
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import billing
from fluctara.billing.provider_contracts import BillingProviderError
from fluctara.billing.subscriptions import SubscriptionBilling
from tests.integration.test_billing_routes import _polar_signed_post
from tests.integration.test_checkout_admission import client as client
from tests.integration.test_membership_provider_quotes import _configure, _provider

_USER = "checkout-test"
_SHORT_TTL_S = 0.05


def _state(period_end: str) -> bytes:
    """Polar customer state with one premium subscription ending at ``period_end``."""
    return json.dumps(
        {
            "id": "customer-1",
            "active_subscriptions": [
                {
                    "id": "sub-1",
                    "product_id": "test-premium",
                    "status": "active",
                    "current_period_start": datetime.now(UTC).isoformat(),
                    "current_period_end": period_end,
                }
            ],
        }
    ).encode()


def _future() -> str:
    return (datetime.now(UTC) + timedelta(days=20)).isoformat()


@contextmanager
def _switching_provider(first: bytes) -> Iterator[tuple[str, dict[str, bytes]]]:
    """A local Polar stand-in whose answer the test can switch while it runs."""
    answer = {"payload": first}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            payload = answer["payload"]
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", answer
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=120)


_NO_SUBSCRIPTION = json.dumps({"id": "customer-1", "active_subscriptions": []}).encode()


def _short_ttl_engine(monkeypatch: pytest.MonkeyPatch) -> SubscriptionBilling:
    engine = SubscriptionBilling(subscription_cache_ttl_s=_SHORT_TTL_S)
    monkeypatch.setattr(billing, "_engine", engine)
    return engine


def test_a_second_read_within_the_ttl_reuses_polars_answer(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _provider(_state(_future())) as (base, requests):
        _configure(monkeypatch, base)
        first = client.get("/api/v1/billing/tier")
        second = client.get("/api/v1/billing/tier")
    assert first.json() == second.json() == {"tier": "PREMIUM"}
    assert len(requests) == 1


def test_an_outage_keeps_a_paying_account_within_its_paid_period(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Polar is gone and the cached answer is older than the TTL: it is still served."""
    with _provider(_state(_future())) as (base, _requests):
        _configure(monkeypatch, base)
        _short_ttl_engine(monkeypatch)
        assert client.get("/api/v1/billing/tier").json() == {"tier": "PREMIUM"}
    time.sleep(_SHORT_TTL_S * 2)
    outage = client.get("/api/v1/billing/tier")
    assert (outage.status_code, outage.json()) == (200, {"tier": "PREMIUM"})
    listening = client.get("/api/v1/membership/listening")
    assert listening.status_code == 200
    assert listening.json()["policy"]["tier"] == "PREMIUM"


@pytest.mark.parametrize(
    "period_end",
    [
        (datetime.now(UTC) - timedelta(days=1)).isoformat(),
        "",
        "not-a-date",
        "2999-01-01T00:00:00",
    ],
    ids=["ended", "missing", "unreadable", "without a timezone"],
)
def test_an_outage_fails_closed_when_the_paid_period_is_not_known_to_last(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, period_end: str
) -> None:
    with _provider(_state(period_end)) as (base, _requests):
        _configure(monkeypatch, base)
        _short_ttl_engine(monkeypatch)
        client.get("/api/v1/billing/tier")
    time.sleep(_SHORT_TTL_S * 2)
    assert client.get("/api/v1/billing/tier").status_code == 503


def test_an_answer_naming_no_subscription_is_not_cached(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A subscription bought or renewed at Polar counts at once, without any webhook."""
    with _switching_provider(_NO_SUBSCRIPTION) as (base, answer):
        _configure(monkeypatch, base)
        assert client.get("/api/v1/billing/tier").json() == {"tier": "FREE"}
        answer["payload"] = _state(_future())
        assert client.get("/api/v1/billing/tier").json() == {"tier": "PREMIUM"}


def test_an_answer_naming_no_subscription_forgets_the_cached_one(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Once Polar says the subscription is gone, a later outage cannot bring it back."""
    with _switching_provider(_state(_future())) as (base, answer):
        _configure(monkeypatch, base)
        _short_ttl_engine(monkeypatch)
        assert client.get("/api/v1/billing/tier").json() == {"tier": "PREMIUM"}
        time.sleep(_SHORT_TTL_S * 2)
        answer["payload"] = _NO_SUBSCRIPTION
        assert client.get("/api/v1/billing/tier").json() == {"tier": "FREE"}
    time.sleep(_SHORT_TTL_S * 2)
    assert client.get("/api/v1/billing/tier").status_code == 503


def test_an_outage_grants_nothing_new(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """An account with no cached answer gets no membership while Polar is down."""
    with _provider(_state(_future())) as (base, requests):
        pass
    _configure(monkeypatch, base)
    response = client.get("/api/v1/billing/tier")
    assert response.status_code == 503
    assert "tier" not in response.json()
    assert requests == []


def test_a_verified_webhook_drops_the_cached_answer(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "whsec_" + base64.b64encode(b"0123456789abcdef0123456789abcdef").decode()
    monkeypatch.setenv("POLAR_WEBHOOK_SECRET", secret)
    with _provider(_state(_future())) as (base, requests):
        _configure(monkeypatch, base)
        client.get("/api/v1/billing/tier")
        webhook = _polar_signed_post(
            client,
            secret,
            {
                "type": "subscription.updated",
                "data": {"id": "sub-1", "metadata": {"user_id": _USER}},
            },
        )
        assert webhook.status_code == 200
        client.get("/api/v1/billing/tier")
    assert len(requests) == 2


def test_an_answer_in_flight_during_an_invalidation_is_not_kept(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A webhook that lands while Polar is answering wins: the answer is not cached."""
    entered, release, replied = Event(), Event(), Event()
    with _provider(_state(_future()), waiting=(entered, release, replied)) as (base, requests):
        _configure(monkeypatch, base)
        engine = SubscriptionBilling()
        monkeypatch.setattr(billing, "_engine", engine)
        reader = Thread(target=engine.get_subscription, args=(_USER,), daemon=True)
        reader.start()
        assert entered.wait(timeout=120)
        engine.invalidate_subscription(_USER)
        release.set()
        reader.join(timeout=120)
        assert not reader.is_alive()
        engine.get_subscription(_USER)
    assert len(requests) == 2


def test_a_cancellation_drops_the_cached_answer_even_when_polar_refuses(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The local Polar stand-in refuses the revocation; the cached answer still goes."""
    with _provider(_state(_future())) as (base, requests):
        _configure(monkeypatch, base)
        engine = SubscriptionBilling()
        monkeypatch.setattr(billing, "_engine", engine)
        engine.get_subscription(_USER)
        with pytest.raises(BillingProviderError):
            engine.cancel_subscription(_USER)
        engine.get_subscription(_USER)
    assert [request.get("path", "").endswith("/state") for request in requests] == [True] * 3


def test_a_cancellation_polar_finds_nothing_to_cancel_drops_the_cached_answer(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Polar names no subscription when asked to cancel: the cached premium answer goes."""
    with _switching_provider(_state(_future())) as (base, answer):
        _configure(monkeypatch, base)
        engine = SubscriptionBilling()
        monkeypatch.setattr(billing, "_engine", engine)
        assert client.get("/api/v1/billing/tier").json() == {"tier": "PREMIUM"}
        answer["payload"] = _NO_SUBSCRIPTION
        assert engine.cancel_subscription(_USER) is False
        assert client.get("/api/v1/billing/tier").json() == {"tier": "FREE"}


@contextmanager
def _failing_provider(
    first: bytes, held: tuple[Event, Event]
) -> Iterator[tuple[str, dict[str, bool]]]:
    """A local Polar stand-in that answers ``first`` until told to hold a request and fail it."""
    mode = {"fail": False}
    entered, release = held

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if mode["fail"]:
                entered.set()
                release.wait(timeout=120)
                self.send_response(503)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(first)))
            self.end_headers()
            self.wfile.write(first)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", mode
    finally:
        release.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=120)


def test_an_outage_read_in_flight_during_an_invalidation_serves_nothing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Polar fails a read a webhook overtook: the entry read before the call is not served."""
    entered, release = Event(), Event()
    with _failing_provider(_state(_future()), (entered, release)) as (base, mode):
        _configure(monkeypatch, base)
        engine = _short_ttl_engine(monkeypatch)
        assert engine.get_subscription(_USER) is not None
        time.sleep(_SHORT_TTL_S * 2)
        mode["fail"] = True
        outcome: dict[str, object] = {}

        def read() -> None:
            try:
                outcome["answer"] = engine.get_subscription(_USER)
            except BillingProviderError as exc:
                outcome["error"] = exc

        reader = Thread(target=read, daemon=True)
        reader.start()
        assert entered.wait(timeout=120)
        engine.invalidate_subscription(_USER)
        release.set()
        reader.join(timeout=120)
        assert not reader.is_alive()
    assert "answer" not in outcome
    assert isinstance(outcome["error"], BillingProviderError)


@pytest.mark.parametrize("ttl", [0.0, -1.0, math.inf, math.nan, True])
def test_the_cache_ttl_must_be_positive_and_finite(ttl: float) -> None:
    """A boolean is refused too: ``True`` would otherwise pass as one second."""
    with pytest.raises(ValueError, match="subscription_cache_ttl_s"):
        SubscriptionBilling(subscription_cache_ttl_s=ttl)
