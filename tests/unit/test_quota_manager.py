# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Quota Manager Middleware
"""Unit tests for the per-user quota middleware's memory-eviction sweep."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.middleware import auth as auth_module
from fluctara.middleware import quota_manager as qm
from fluctara.middleware.auth import AuthMiddleware
from fluctara.middleware.quota_manager import QuotaManagerMiddleware
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def test_sweep_evicts_stale_users() -> None:
    # Users not seen within two reset windows are evicted so the counter maps do
    # not grow with every user_id ever seen.
    mw = QuotaManagerMiddleware(FastAPI())
    now = 500_000.0
    mw._reset_times["stale"] = now - (mw._day_seconds * 2 + 1)
    mw._counters["stale"]["_total"] = 9
    mw._reset_times["active"] = now - 10
    mw._counters["active"]["_total"] = 3

    mw._sweep(now)

    assert "stale" not in mw._reset_times
    assert "stale" not in mw._counters
    assert "active" in mw._reset_times
    assert mw._counters["active"]["_total"] == 3


# A non-exempt, unrouted path: AuthMiddleware still requires a valid token (so the
# authenticated identity is populated), routing returns 404, but QuotaManager has
# already metered the request. This lets the quota be exercised without depending
# on any real endpoint's behaviour.
_AUTHED_PATH = "/api/v1/zzz-nonexistent-for-quota-test"


def _bearer(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(user_id, _AUTH_SECRET)}"}


class TestQuotaWiredAfterAuth:
    """QuotaManager must run *after* AuthMiddleware in the assembled app.

    If it runs before auth (as it did when registered outside AuthMiddleware),
    request.state.user_id / .tier are unset, so every request is metered under a
    single shared "anonymous" bucket at the default "free" tier — collapsing all
    users into one quota and ignoring tier. These tests assert the request-phase
    order through the real create_app() stack, not an isolated instance.
    """

    def test_quota_is_metered_per_authenticated_user(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Shrink the free global quota so the limit is reached in a few requests.
        monkeypatch.setitem(qm.TIER_QUOTAS, "free", 3)
        client = TestClient(create_app())

        alice = _bearer("alice")
        # Three requests are allowed (404 from routing), the fourth trips the quota.
        assert [client.get(_AUTHED_PATH, headers=alice).status_code for _ in range(3)] == [
            404,
            404,
            404,
        ]
        assert client.get(_AUTHED_PATH, headers=alice).status_code == 429

        # A different user is unaffected: with the bug both share the anonymous
        # bucket and Bob would already be at 429. Per-user isolation ⇒ 404.
        assert client.get(_AUTHED_PATH, headers=_bearer("bob")).status_code == 404

    def test_resource_quota_is_metered_per_authenticated_user(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Request-counted resource protection stays account-scoped.

        Sessions are the remaining request-counted resource; exports moved to durable units
        charged only on successful deliverable exports.
        """
        monkeypatch.setitem(qm.RESOURCE_QUOTAS["free"], "sessions", 2)
        client = TestClient(create_app())
        path = "/api/v1/sessions/zzz-nonexistent"
        alice = _bearer("alice")
        assert client.get(path, headers=alice).status_code == 404
        assert client.get(path, headers=alice).status_code == 404
        trip = client.get(path, headers=alice)
        assert trip.status_code == 429
        assert trip.json()["resource"] == "sessions"
        assert client.get(path, headers=_bearer("bob")).status_code == 404

    def test_reporting_and_personal_data_exports_are_not_request_counted(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Reporting reads and the personal-data export path never trip a request counter."""
        monkeypatch.setitem(qm.RESOURCE_QUOTAS["free"], "exports", 1)
        client = TestClient(create_app())
        alice = _bearer("alice")
        for path in ("/api/v1/reporting/zzz-nonexistent", "/api/v1/data/export/zzz"):
            statuses = {client.get(path, headers=alice).status_code for _ in range(4)}
            assert 429 not in statuses

    def test_enterprise_tier_is_honoured(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Free tier is capped at 1, but the enterprise user must not be limited —
        # proving request.state.tier (set by AuthMiddleware) reaches QuotaManager.
        monkeypatch.setitem(qm.TIER_QUOTAS, "free", 1)
        monkeypatch.setattr(auth_module, "_ENTERPRISE_IDS", frozenset({"vip"}))
        client = TestClient(create_app())

        # A free user is limited after the first request.
        assert client.get(_AUTHED_PATH, headers=_bearer("free-user")).status_code == 404
        assert client.get(_AUTHED_PATH, headers=_bearer("free-user")).status_code == 429

        # The enterprise user sails past the free cap on its own generous quota.
        vip = _bearer("vip")
        assert [client.get(_AUTHED_PATH, headers=vip).status_code for _ in range(5)] == [404] * 5


def test_quota_middleware_is_inner_of_auth_in_app() -> None:
    """Structural guard: in the assembled stack QuotaManager is registered inside
    AuthMiddleware. add_middleware inserts outermost-last, so the inner layer has
    the higher index in user_middleware."""
    app = create_app()
    classes: list[Any] = [m.cls for m in app.user_middleware]
    assert classes.index(QuotaManagerMiddleware) > classes.index(AuthMiddleware)


@pytest.mark.parametrize(
    ("host", "key"),
    [
        ("203.0.113.7", "anonymous:203.0.113.7"),
        ("2001:db8:1:2:aaaa::1", "anonymous:2001:db8:1:2::/64"),
        ("2001:db8:1:2:bbbb::9", "anonymous:2001:db8:1:2::/64"),
        ("::ffff:198.51.100.4", "anonymous:198.51.100.4"),
        ("testclient", "anonymous:unknown"),
        ("", "anonymous:unknown"),
        (None, "anonymous:unknown"),
    ],
)
def test_anonymous_key_groups_clients_by_network(host: str | None, key: str) -> None:
    """IPv4 per address, IPv6 per /64, mapped IPv4 as IPv4, anything else unknown."""
    assert qm.anonymous_key(host) == key


# Public (AuthMiddleware-exempt) and unrouted: reaches QuotaManager without a token and
# answers 404, so anonymous metering is observed through the real stack.
_PUBLIC_PATH = "/api/v1/membership/tiers/zzz-nonexistent-for-quota-test"


class TestAnonymousQuota:
    """Unauthenticated traffic is metered per client network, never in one shared bucket."""

    def test_each_anonymous_client_has_its_own_budget(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """One client exhausting its budget does not refuse another client."""
        monkeypatch.setitem(qm.TIER_QUOTAS, "free", 2)
        app = create_app()
        first = TestClient(app, client=("203.0.113.7", 50000))
        second = TestClient(app, client=("198.51.100.4", 50001))

        assert [first.get(_PUBLIC_PATH).status_code for _ in range(2)] == [404, 404]
        assert first.get(_PUBLIC_PATH).status_code == 429
        assert second.get(_PUBLIC_PATH).status_code == 404

    def test_ipv6_clients_in_one_slash_64_share_a_budget(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Rotating addresses inside one /64 does not buy a fresh budget."""
        monkeypatch.setitem(qm.TIER_QUOTAS, "free", 2)
        app = create_app()
        assert TestClient(app, client=("2001:db8:1:2::1", 1)).get(_PUBLIC_PATH).status_code == 404
        assert TestClient(app, client=("2001:db8:1:2::2", 2)).get(_PUBLIC_PATH).status_code == 404
        assert TestClient(app, client=("2001:db8:1:2::3", 3)).get(_PUBLIC_PATH).status_code == 429
        assert TestClient(app, client=("2001:db8:1:3::1", 4)).get(_PUBLIC_PATH).status_code == 404

    def test_health_and_payment_webhooks_are_never_metered(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """With the client's budget spent, the liveness probe and webhooks still get through."""
        monkeypatch.setitem(qm.TIER_QUOTAS, "free", 1)
        client = TestClient(create_app(), client=("203.0.113.7", 50000))
        assert client.get(_PUBLIC_PATH).status_code == 404
        assert client.get(_PUBLIC_PATH).status_code == 429

        assert client.get("/health").status_code == 200
        for path in sorted(qm.QUOTA_EXEMPT_PATHS - {"/health"}):
            assert client.post(path, content=b"{}").status_code != 429


def test_tracked_keys_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Past the cap the least recently reset keys go, leaving a tenth of the cap free."""
    monkeypatch.setattr(qm, "MAX_TRACKED_KEYS", 10)
    mw = QuotaManagerMiddleware(FastAPI())
    for index in range(11):
        mw._reset_times[f"k{index}"] = float(index)
        mw._counters[f"k{index}"]["_total"] = 1

    mw._evict_oldest()

    assert sorted(mw._reset_times, key=lambda key: int(key[1:])) == [f"k{i}" for i in range(2, 11)]
    assert set(mw._counters) == set(mw._reset_times)


def test_new_clients_beyond_the_cap_trigger_eviction(monkeypatch: pytest.MonkeyPatch) -> None:
    """The cap is enforced while serving: many distinct clients never exceed it."""
    monkeypatch.setattr(qm, "MAX_TRACKED_KEYS", 3)
    app = FastAPI()
    app.add_middleware(QuotaManagerMiddleware)

    @app.get("/ping")
    async def ping() -> dict[str, bool]:
        return {"ok": True}

    middleware: list[QuotaManagerMiddleware] = []
    original = QuotaManagerMiddleware.__init__

    def capture(self: QuotaManagerMiddleware, *args: Any, **kwargs: Any) -> None:
        original(self, *args, **kwargs)
        middleware.append(self)

    monkeypatch.setattr(QuotaManagerMiddleware, "__init__", capture)
    for index in range(6):
        assert TestClient(app, client=(f"203.0.113.{index}", 1)).get("/ping").status_code == 200
    assert middleware and len(middleware[0]._reset_times) <= 3
