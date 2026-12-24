# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Quota Manager Middleware
"""Exercise production quota boundaries, billing, listening admissions and key eviction."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from secrets import token_urlsafe
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response

from fluctara.api.v1 import billing as billing_routes
from fluctara.billing.listening_store import ListeningStore
from fluctara.billing.subscriptions import BillingProviderError, SubscriptionBilling
from fluctara.contracts.ambient_playback import AMBIENT_CHUNK_PATH
from fluctara.middleware import quota_manager as qm
from fluctara.middleware.auth import AuthMiddleware
from fluctara.middleware.quota_manager import LISTENING_ADMISSION_HEADER, QuotaManagerMiddleware
from fluctara.middleware.shared_counters import SqliteSharedCounterStore
from fluctara.platform.auth import create_token
from fluctara.platform.membership import Tier
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.sleep.tmr import SLEEP_AUDIO_RENDER_PATH
from tests.e2e.disposable_runtime import isolate_runtime_environment
from tests.unit._perf_budget import perf_budget


def _consume(
    store: SqliteSharedCounterStore,
    subject: str,
    count: int,
    bucket: str = "_total",
    *,
    prior: int = 0,
) -> None:
    """Accumulate real daily usage before sending boundary requests through HTTP."""
    assert count > 0
    for expected in range(prior + 1, prior + count + 1):
        assert (
            store.increment_quota(subject_key=subject, bucket=bucket, window_seconds=86400)
            == expected
        )


@pytest.fixture
def local_billing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SubscriptionBilling]:
    """Use a fresh billing ledger with local checkout and no live provider."""
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    engine = SubscriptionBilling()
    monkeypatch.setattr(billing_routes, "_engine", engine)
    try:
        assert engine.provider == "demo"
        yield engine
    finally:
        engine._store.close()


@pytest.fixture
def quota_app(
    local_billing: SubscriptionBilling, monkeypatch: pytest.MonkeyPatch
) -> Iterator[FastAPI]:
    """Use SQLite shared-cache counters through the complete middleware stack."""
    monkeypatch.setenv("FLUCTARA_SHARED_COUNTERS_DB_PATH", ":memory:")
    monkeypatch.delenv("FLUCTARA_REDIS_URL", raising=False)
    app = create_app()
    assert isinstance(app.state.shared_counters, SqliteSharedCounterStore)
    try:
        yield app
    finally:
        app.state.shared_counters.close()


def _subscribe(user_id: str, tier: str = "PRO", *, subscription_id: str | None = None) -> None:
    """Complete a local checkout using the same billing engine as quota resolution."""
    engine = billing_routes.billing_engine()
    assert engine.provider == "demo"
    checkout = engine.create_checkout_session(user_id, tier)
    assert (
        engine.complete_checkout(
            checkout.session_id, owner=user_id, stripe_subscription_id=subscription_id
        )
        is not None
    )


def test_sweep_evicts_stale_users(tmp_path: Path) -> None:
    """Stale sweep, shared SQLite counters and admitted listening chunks enforce quota rules."""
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

    # Shared SQLite counter backend meters daily totals across requests without local reset maps.
    shared_store = SqliteSharedCounterStore(tmp_path / "quota_shared.db")
    try:
        shared_app = FastAPI()
        shared_app.add_middleware(QuotaManagerMiddleware, counter_store=shared_store)

        @shared_app.get("/ping")
        async def _shared_ping() -> dict[str, bool]:
            return {"ok": True}

        _consume(shared_store, "anonymous:203.0.113.44", qm.TIER_QUOTAS["free"] - 2)
        shared_client = TestClient(shared_app, client=("203.0.113.44", 50000))
        assert [shared_client.get("/ping").status_code for _ in range(3)] == [200, 200, 429]
    finally:
        shared_store.close()

    # Admitted ambient and sleep slices meter against ListeningStore and fail closed on faults.
    listening_store = ListeningStore(str(tmp_path / "listening_quota_unit.db"))
    try:
        ts = datetime(2026, 12, 7, 8, 0, tzinfo=UTC)
        ambient_adm = listening_store.admit(
            "ambient-u", "intent-amb", "plan:ambient", 2.0, Tier.PREMIUM, ts
        )
        assert listening_store.start(ambient_adm.admission_id, "ambient-u") is True
        sleep_adm = listening_store.admit(
            "sleep-u", "intent-slp", "plan:sleep", 6.0, Tier.PREMIUM, ts
        )
        assert listening_store.start(sleep_adm.admission_id, "sleep-u") is True

        listen_app = FastAPI()
        listen_app.state.listening_store = listening_store
        listening_quota = QuotaManagerMiddleware(listen_app, default_tier="premium")
        listen_app.middleware("http")(listening_quota.dispatch)

        @listen_app.middleware("http")
        async def _attach_identity(request: Request, call_next: Any) -> Response:
            request.state.user_id = request.headers.get("x-test-user", "ambient-u")
            request.state.tier = "premium"
            resp: Response = await call_next(request)
            return resp

        @listen_app.post(AMBIENT_CHUNK_PATH)
        async def _ambient_chunk() -> PlainTextResponse:
            return PlainTextResponse("ambient-ok", status_code=200)

        @listen_app.post(SLEEP_AUDIO_RENDER_PATH)
        async def _sleep_render(request: Request) -> Response:
            mode = request.headers.get("x-sleep-mode", "state")
            if mode == "state":
                request.state.sleep_rendered_seconds = 4.0
                return PlainTextResponse("sleep-state", status_code=200)
            if mode == "header":
                return PlainTextResponse(
                    "sleep-header",
                    status_code=200,
                    headers={"X-Fluctara-Sleep-Slice-Seconds": "2.0"},
                )
            if mode == "non2xx":
                return PlainTextResponse("bad-range", status_code=422)
            if mode == "bool":
                request.state.sleep_rendered_seconds = True
                return PlainTextResponse("bool-slice", status_code=200)
            if mode == "nan":
                return PlainTextResponse(
                    "nan-slice",
                    status_code=200,
                    headers={"X-Fluctara-Sleep-Slice-Seconds": "nan"},
                )
            if mode == "over60":
                return PlainTextResponse(
                    "over-slice",
                    status_code=200,
                    headers={"X-Fluctara-Sleep-Slice-Seconds": "65.0"},
                )
            if mode == "badstr":
                return PlainTextResponse(
                    "bad-slice",
                    status_code=200,
                    headers={"X-Fluctara-Sleep-Slice-Seconds": "not-a-float"},
                )
            if mode == "missing":
                return PlainTextResponse("missing-slice", status_code=200)
            if mode == "exhaust":
                request.state.sleep_rendered_seconds = 60.0
                return PlainTextResponse("exhaust-slice", status_code=200)
            if mode == "meter_fault":
                request.state.sleep_rendered_seconds = 2.0
                listening_store.close()
                return PlainTextResponse("fault-slice", status_code=200)
            return PlainTextResponse("unknown", status_code=200)

        with TestClient(listen_app) as tc:
            # Ambient: valid admission skips daily _total; blank/foreign/broken store fall back.
            assert (
                tc.post(
                    AMBIENT_CHUNK_PATH,
                    headers={
                        "x-test-user": "ambient-u",
                        LISTENING_ADMISSION_HEADER: ambient_adm.admission_id,
                    },
                ).status_code
                == 200
            )
            assert listening_quota._counters["ambient-u"]["_total"] == 0
            assert (
                tc.post(AMBIENT_CHUNK_PATH, headers={"x-test-user": "ambient-u"}).status_code == 200
            )
            assert listening_quota._counters["ambient-u"]["_total"] == 1
            assert (
                tc.post(
                    AMBIENT_CHUNK_PATH,
                    headers={
                        "x-test-user": "other-u",
                        LISTENING_ADMISSION_HEADER: ambient_adm.admission_id,
                    },
                ).status_code
                == 200
            )
            assert listening_quota._counters["other-u"]["_total"] == 1

            # Sleep: active admission meters state/header slices, skips non-2xx, 429s exhaustion.
            sleep_hdr = {
                "x-test-user": "sleep-u",
                LISTENING_ADMISSION_HEADER: sleep_adm.admission_id,
            }
            assert (
                tc.post(
                    SLEEP_AUDIO_RENDER_PATH, headers={**sleep_hdr, "x-sleep-mode": "state"}
                ).status_code
                == 200
            )
            assert (
                tc.post(
                    SLEEP_AUDIO_RENDER_PATH, headers={**sleep_hdr, "x-sleep-mode": "header"}
                ).status_code
                == 200
            )
            assert listening_store.ambient_seconds_used(
                sleep_adm.admission_id, "sleep-u"
            ) == pytest.approx(6.0)
            for mode, code in (
                ("non2xx", 422),
                ("bool", 200),
                ("nan", 200),
                ("over60", 200),
                ("badstr", 200),
                ("missing", 200),
            ):
                assert (
                    tc.post(
                        SLEEP_AUDIO_RENDER_PATH, headers={**sleep_hdr, "x-sleep-mode": mode}
                    ).status_code
                    == code
                )
            assert listening_store.ambient_seconds_used(
                sleep_adm.admission_id, "sleep-u"
            ) == pytest.approx(6.0)

            # Exhaust remaining 64 s slack: first 60 s succeeds, next 60 s triggers 429.
            assert (
                tc.post(
                    SLEEP_AUDIO_RENDER_PATH, headers={**sleep_hdr, "x-sleep-mode": "exhaust"}
                ).status_code
                == 200
            )
            over = tc.post(
                SLEEP_AUDIO_RENDER_PATH, headers={**sleep_hdr, "x-sleep-mode": "exhaust"}
            )
            assert over.status_code == 429
            assert over.json()["detail"] == "Listening admission duration exhausted"

            # Blank header or unowned admission falls back to daily _total.
            assert (
                tc.post(SLEEP_AUDIO_RENDER_PATH, headers={"x-test-user": "sleep-u"}).status_code
                == 200
            )
            assert listening_quota._counters["sleep-u"]["_total"] == 1
            assert (
                tc.post(
                    SLEEP_AUDIO_RENDER_PATH,
                    headers={
                        "x-test-user": "other-sleep",
                        LISTENING_ADMISSION_HEADER: sleep_adm.admission_id,
                    },
                ).status_code
                == 200
            )
            assert listening_quota._counters["other-sleep"]["_total"] == 1

            # Store fault inside _meter_admitted_sleep_chunk fails closed with 429.
            fault_meter = tc.post(
                SLEEP_AUDIO_RENDER_PATH,
                headers={**sleep_hdr, "x-sleep-mode": "meter_fault"},
            )
            assert fault_meter.status_code == 429

            # With broken listening_store on app.state, ambient & sleep checks fall back to _total.
            assert (
                tc.post(
                    AMBIENT_CHUNK_PATH,
                    headers={
                        "x-test-user": "broken-amb",
                        LISTENING_ADMISSION_HEADER: ambient_adm.admission_id,
                    },
                ).status_code
                == 200
            )
            assert listening_quota._counters["broken-amb"]["_total"] == 1
            assert (
                tc.post(
                    SLEEP_AUDIO_RENDER_PATH,
                    headers={
                        "x-test-user": "broken-slp",
                        LISTENING_ADMISSION_HEADER: sleep_adm.admission_id,
                    },
                ).status_code
                == 200
            )
            assert listening_quota._counters["broken-slp"]["_total"] == 1
    finally:
        listening_store.close()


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

    def test_quota_is_metered_per_authenticated_user(self, quota_app: FastAPI) -> None:
        """One exhausted account does not consume another account's budget."""
        limit = qm.TIER_QUOTAS["free"]
        _consume(quota_app.state.shared_counters, "alice", limit - 3)
        client = TestClient(quota_app)
        alice = _bearer("alice")
        assert [client.get(_AUTHED_PATH, headers=alice).status_code for _ in range(3)] == [404] * 3
        denied = client.get(_AUTHED_PATH, headers=alice)
        assert denied.status_code == 429
        assert denied.json() == {
            "detail": "Daily request quota exceeded",
            "tier": "free",
            "limit": limit,
        }
        assert client.get(_AUTHED_PATH, headers=_bearer("bob")).status_code == 404

    def test_resource_quota_is_metered_per_authenticated_user(self, quota_app: FastAPI) -> None:
        """Session counts are account-specific even on the same client network."""
        limit = qm.RESOURCE_QUOTAS["free"]["sessions"]
        _consume(quota_app.state.shared_counters, "alice", limit - 2, "sessions")
        client = TestClient(quota_app)
        path = "/api/v1/sessions/zzz-nonexistent"
        alice = _bearer("alice")
        assert client.get(path, headers=alice).status_code == 404
        assert client.get(path, headers=alice).status_code == 404
        trip = client.get(path, headers=alice)
        assert trip.status_code == 429
        assert trip.json() == {
            "detail": "Daily sessions quota exceeded",
            "tier": "free",
            "resource": "sessions",
            "limit": limit,
        }
        assert client.get(path, headers=_bearer("bob")).status_code == 404

    def test_reporting_and_personal_data_exports_are_not_request_counted(
        self, quota_app: FastAPI
    ) -> None:
        """Reporting and personal-data access stay available at the export limit."""
        limit = qm.RESOURCE_QUOTAS["free"]["exports"]
        store = quota_app.state.shared_counters
        _consume(store, "alice", limit, "exports")
        client = TestClient(quota_app)
        alice = _bearer("alice")
        for path in ("/api/v1/reporting/zzz-nonexistent", "/api/v1/data/export/zzz"):
            statuses = {client.get(path, headers=alice).status_code for _ in range(4)}
            assert 429 not in statuses
        _consume(store, "alice", 1, "exports", prior=limit)

    @pytest.mark.timeout(perf_budget(60.0, coverage_multiplier=2.0))
    def test_enterprise_tier_is_honoured(self, tmp_path: Path) -> None:
        """Apply the import-time enterprise allowlist in a fresh server process."""
        root = Path(__file__).resolve().parents[2]
        env = os.environ.copy()
        isolate_runtime_environment(
            env,
            {
                "PYTHONOPTIMIZE": "0",
                "PYTHONPATH": os.pathsep.join((str(root), str(root / "src"))),
                "FLUCTARA_AUTH_SECRET": token_urlsafe(32),
                "FLUCTARA_ENTERPRISE_USERS": "other, vip ",
                "FLUCTARA_SHARED_COUNTERS_DB_PATH": ":memory:",
                "FLUCTARA_AUTH_DB_PATH": str(tmp_path / "auth.db"),
                "FLUCTARA_DB_PATH": str(tmp_path / "app.db"),
                "FLUCTARA_BILLING_DB_PATH": str(tmp_path / "billing.db"),
            },
        )
        subprocess.run(
            [
                sys.executable,
                "-c",
                "from tests.unit.test_quota_manager import _enterprise_requests\n"
                "_enterprise_requests()",
            ],
            cwd=tmp_path,
            env=env,
            check=True,
            timeout=perf_budget(45.0, coverage_multiplier=2.0),
        )


def _enterprise_requests() -> None:
    """Only the enterprise account may continue past the free allowance."""
    quota_app = create_app()
    try:
        assert isinstance(quota_app.state.shared_counters, SqliteSharedCounterStore)
        limit = qm.TIER_QUOTAS["free"]
        for user in ("free-user", "vip"):
            _consume(quota_app.state.shared_counters, user, limit - 1)
        client = TestClient(quota_app)
        assert client.get(_AUTHED_PATH, headers=_bearer("free-user")).status_code == 404
        assert client.get(_AUTHED_PATH, headers=_bearer("free-user")).status_code == 429
        vip = _bearer("vip")
        assert [client.get(_AUTHED_PATH, headers=vip).status_code for _ in range(5)] == [404] * 5
    finally:
        quota_app.state.shared_counters.close()
        billing_routes.billing_engine()._store.close()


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

    def test_each_anonymous_client_has_its_own_budget(self, quota_app: FastAPI) -> None:
        """One client exhausting its budget does not refuse another client."""
        _consume(
            quota_app.state.shared_counters, "anonymous:203.0.113.7", qm.TIER_QUOTAS["free"] - 2
        )
        app = quota_app
        first = TestClient(app, client=("203.0.113.7", 50000))
        second = TestClient(app, client=("198.51.100.4", 50001))

        assert [first.get(_PUBLIC_PATH).status_code for _ in range(2)] == [404, 404]
        assert first.get(_PUBLIC_PATH).status_code == 429
        assert second.get(_PUBLIC_PATH).status_code == 404

    def test_ipv6_clients_in_one_slash_64_share_a_budget(self, quota_app: FastAPI) -> None:
        """Rotating addresses inside one /64 does not buy a fresh budget."""
        _consume(
            quota_app.state.shared_counters,
            "anonymous:2001:db8:1:2::/64",
            qm.TIER_QUOTAS["free"] - 2,
        )
        app = quota_app
        assert TestClient(app, client=("2001:db8:1:2::1", 1)).get(_PUBLIC_PATH).status_code == 404
        assert TestClient(app, client=("2001:db8:1:2::2", 2)).get(_PUBLIC_PATH).status_code == 404
        assert TestClient(app, client=("2001:db8:1:2::3", 3)).get(_PUBLIC_PATH).status_code == 429
        assert TestClient(app, client=("2001:db8:1:3::1", 4)).get(_PUBLIC_PATH).status_code == 404

    def test_health_and_payment_webhooks_are_never_metered(self, quota_app: FastAPI) -> None:
        """With the client's budget spent, the liveness probe and webhooks still get through."""
        _consume(
            quota_app.state.shared_counters, "anonymous:203.0.113.7", qm.TIER_QUOTAS["free"] - 1
        )
        client = TestClient(quota_app, client=("203.0.113.7", 50000))
        assert client.get(_PUBLIC_PATH).status_code == 404
        assert client.get(_PUBLIC_PATH).status_code == 429

        assert client.get("/health").status_code == 200
        for path in sorted(qm.QUOTA_EXEMPT_PATHS - {"/health"}):
            assert client.post(path, content=b"{}").status_code != 429


async def _ping(request: Request) -> PlainTextResponse:
    """Return the accepted caller's address through the middleware dispatch contract."""
    assert request.client is not None
    return PlainTextResponse(request.client.host)


async def _fill_clients(mw: QuotaManagerMiddleware, count: int) -> None:
    """Process distinct IPv4 callers through quota dispatch, without a socket per caller."""
    for index in range(count):
        host = f"10.{index >> 16}.{(index >> 8) & 255}.{index & 255}"
        request = Request(
            {"type": "http", "method": "GET", "path": "/ping", "headers": [], "client": (host, 1)}
        )
        response = await mw.dispatch(request, _ping)
        assert response.status_code == 200
        assert response.body == host.encode()


def test_tracked_keys_are_bounded() -> None:
    """The first key above the real cap releases exactly a tenth of the slots."""
    mw = QuotaManagerMiddleware(FastAPI())
    cap = qm.MAX_TRACKED_KEYS
    asyncio.run(_fill_clients(mw, cap))
    assert len(mw._reset_times) == cap
    before = list(mw._reset_times)
    assert TestClient(mw, client=("203.0.113.7", 1)).get("/ping").status_code == 404
    expected = set(before[cap // 10 + 1 :]) | {"anonymous:203.0.113.7"}
    assert set(mw._reset_times) == expected
    assert set(mw._counters) == expected


def test_new_clients_beyond_the_cap_trigger_eviction() -> None:
    """Check rolling windows and inline sweeps against retained usage timestamps."""
    app = FastAPI()

    @app.get("/ping")
    async def ping() -> dict[str, bool]:
        return {"ok": True}

    mw = QuotaManagerMiddleware(app)
    cap = qm.MAX_TRACKED_KEYS
    asyncio.run(_fill_clients(mw, cap + 1))
    assert len(mw._reset_times) == cap - cap // 10
    assert set(mw._counters) == set(mw._reset_times)
    assert "anonymous:10.0.0.0" not in mw._reset_times

    subject = "anonymous:198.51.100.10"
    client_a = TestClient(mw, client=("198.51.100.10", 1))
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/ping",
            "headers": [],
            "client": ("198.51.100.10", 1),
        }
    )

    async def use_budget() -> None:
        for _ in range(qm.TIER_QUOTAS["free"] - 1):
            assert (await mw.dispatch(request, _ping)).status_code == 200

    asyncio.run(use_budget())
    assert client_a.get("/ping").status_code == 200
    # A recent counter remains exhausted, including after an overdue sweep.
    assert client_a.get("/ping").status_code == 429
    mw._last_sweep -= 86_401.0
    assert client_a.get("/ping").status_code == 429
    mw._reset_times[subject] -= 86_401.0
    assert client_a.get("/ping").status_code == 200
    mw._reset_times[subject] -= 86_400 * 3
    mw._last_sweep -= 86_400 * 3
    assert TestClient(mw, client=("198.51.100.11", 2)).get("/ping").status_code == 200
    assert "anonymous:198.51.100.10" not in mw._reset_times
    assert "anonymous:198.51.100.10" not in mw._counters
    assert "anonymous:198.51.100.11" in mw._reset_times


class TestPaidTierQuota:
    """Paid members get their tier's budget; billing is asked only past the default budget."""

    def test_paid_member_is_served_up_to_the_paid_budget(self, quota_app: FastAPI) -> None:
        """Only crossing the default budget queries billing, once per account."""
        _subscribe("paid")
        counters = quota_app.state.shared_counters
        free_limit, paid_limit = qm.TIER_QUOTAS["free"], qm.TIER_QUOTAS["pro"]
        _consume(counters, "paid", free_limit - 2)
        _consume(counters, "free-member", free_limit - 2)
        client = TestClient(quota_app)
        paid = _bearer("paid")
        queries: list[str] = []
        connection = billing_routes.billing_engine()._store._conn
        connection.set_trace_callback(queries.append)
        try:
            assert [client.get(_AUTHED_PATH, headers=paid).status_code for _ in range(2)] == [
                404,
                404,
            ]
            assert not any("FROM subscriptions" in sql for sql in queries)
            assert client.get(_AUTHED_PATH, headers=paid).status_code == 404
            _consume(counters, "paid", paid_limit - free_limit - 2, prior=free_limit + 1)
            assert client.get(_AUTHED_PATH, headers=paid).status_code == 404
            for _ in range(2):
                refused = client.get(_AUTHED_PATH, headers=paid)
                assert refused.status_code == 429
                assert (refused.json()["tier"], refused.json()["limit"]) == ("pro", paid_limit)
            free = _bearer("free-member")
            assert [client.get(_AUTHED_PATH, headers=free).status_code for _ in range(4)] == [
                404,
                404,
                429,
                429,
            ]
        finally:
            connection.set_trace_callback(None)
        reads = [sql for sql in queries if "FROM subscriptions" in sql]
        assert len(reads) == 2
        assert "'paid'" in reads[0] and "'free-member'" in reads[1]

    def test_billing_failure_keeps_the_default_budget_uncached(
        self, quota_app: FastAPI, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Each request above the free limit retries a closed billing database."""
        limit = qm.TIER_QUOTAS["free"]
        _consume(quota_app.state.shared_counters, "alice", limit - 1)
        client = TestClient(quota_app)
        alice = _bearer("alice")
        billing_routes.billing_engine()._store.close()
        qm.logger.addHandler(caplog.handler)
        try:
            with caplog.at_level("WARNING", logger=qm.logger.name):
                assert client.get(_AUTHED_PATH, headers=alice).status_code == 404
                for _ in range(2):
                    caplog.clear()
                    denied = client.get(_AUTHED_PATH, headers=alice)
                    assert denied.status_code == 429
                    assert denied.json()["limit"] == limit
                    assert "quota tier lookup failed; the default tier applies" in caplog.text
                    assert "closed database" in caplog.text
        finally:
            qm.logger.removeHandler(caplog.handler)

    def test_resource_budget_follows_the_paid_tier(self, quota_app: FastAPI) -> None:
        """Paid session usage passes the free boundary and stops at the paid one."""
        _subscribe("paid")
        counters = quota_app.state.shared_counters
        free_limit = qm.RESOURCE_QUOTAS["free"]["sessions"]
        paid_limit = qm.RESOURCE_QUOTAS["pro"]["sessions"]
        _consume(counters, "paid", free_limit - 1, "sessions")
        client = TestClient(quota_app)
        paid = _bearer("paid")
        path = "/api/v1/sessions/zzz-nonexistent"
        assert client.get(path, headers=paid).status_code == 404
        assert client.get(path, headers=paid).status_code == 404
        _consume(counters, "paid", paid_limit - free_limit - 2, "sessions", prior=free_limit + 1)
        assert client.get(path, headers=paid).status_code == 404
        refused = client.get(path, headers=paid)
        assert refused.status_code == 429
        assert refused.json() == {
            "detail": "Daily sessions quota exceeded",
            "resource": "sessions",
            "tier": "pro",
            "limit": paid_limit,
        }


def test_default_tier_answer_is_rechecked_and_paid_answer_kept_for_a_minute(
    local_billing: SubscriptionBilling,
) -> None:
    """A free answer expires after 300 s; a paid one is reused for 60 s, then asked again."""
    mw = QuotaManagerMiddleware(FastAPI())
    start = 1_000.0
    paid_at = start + qm.DEFAULT_TIER_RECHECK_SECONDS + 1
    queries: list[str] = []
    connection = local_billing._store._conn
    connection.set_trace_callback(queries.append)
    try:
        assert asyncio.run(mw._effective_tier("u", start)) == "free"
        _subscribe("u", "PREMIUM")
        assert asyncio.run(mw._effective_tier("u", paid_at - 2)) == "free"
        assert sum("FROM subscriptions" in query for query in queries) == 1
        assert asyncio.run(mw._effective_tier("u", paid_at)) == "premium"
        assert (
            asyncio.run(mw._effective_tier("u", paid_at + qm.PAID_TIER_RECHECK_SECONDS - 1))
            == "premium"
        )
        assert sum("FROM subscriptions" in query for query in queries) == 2
        assert (
            asyncio.run(mw._effective_tier("u", paid_at + qm.PAID_TIER_RECHECK_SECONDS + 1))
            == "premium"
        )
        assert sum("FROM subscriptions" in query for query in queries) == 3
    finally:
        connection.set_trace_callback(None)


def test_a_revoked_paid_tier_loses_its_budget_within_a_minute(
    local_billing: SubscriptionBilling,
) -> None:
    """An ended subscription is free on the next paid recheck."""
    _subscribe("u", subscription_id="sub_quota")
    mw = QuotaManagerMiddleware(FastAPI())
    assert asyncio.run(mw._effective_tier("u", 1_000.0)) == "pro"
    result = local_billing.handle_webhook(
        "customer.subscription.deleted",
        {"id": "sub_quota", "status": "canceled"},
        event_id="evt_quota_ended",
        event_created=int(datetime.now(UTC).timestamp()),
    )
    assert result["action"] == "subscription_state_applied"
    assert qm.resolve_billing_tier("u") == "free"
    assert (
        asyncio.run(mw._effective_tier("u", 1_000.0 + qm.PAID_TIER_RECHECK_SECONDS + 1)) == "free"
    )
    assert qm.PAID_TIER_RECHECK_SECONDS <= 60.0


def test_resolved_tiers_are_dropped_with_their_counters() -> None:
    """Daily reset, the stale sweep and eviction forget the resolved tier too."""
    mw = QuotaManagerMiddleware(FastAPI())
    mw._resolved_tiers["reset"] = ("pro", 0.0)
    mw._reset_times["reset"] = 0.0
    mw._maybe_reset("reset", 86_401.0)
    assert "reset" not in mw._resolved_tiers

    mw._reset_times["stale"] = 0.0
    mw._resolved_tiers["stale"] = ("pro", 0.0)
    mw._sweep(10_000_000.0)
    assert "stale" not in mw._resolved_tiers


def test_eviction_forgets_resolved_tiers(local_billing: SubscriptionBilling) -> None:
    """The oldest authenticated key loses its cached free answer on eviction."""
    mw = QuotaManagerMiddleware(FastAPI())
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/ping",
            "headers": [],
            "client": ("198.51.100.1", 1),
        }
    )
    request.state.user_id = "oldest"

    async def evict() -> None:
        for _ in range(qm.TIER_QUOTAS["free"]):
            assert (await mw.dispatch(request, _ping)).status_code == 200
        assert (await mw.dispatch(request, _ping)).status_code == 429
        assert "oldest" in mw._resolved_tiers
        await _fill_clients(mw, qm.MAX_TRACKED_KEYS)

    asyncio.run(evict())
    assert "oldest" not in mw._reset_times
    assert "oldest" not in mw._resolved_tiers


@pytest.mark.parametrize(
    ("billing_name", "quota_tier"), [("PRO", "pro"), ("FREE", "free"), ("GOLD", "free")]
)
def test_resolve_billing_tier_maps_billing_names(
    local_billing: SubscriptionBilling,
    monkeypatch: pytest.MonkeyPatch,
    billing_name: str,
    quota_tier: str,
) -> None:
    """The billing tier name maps to a quota tier; names without a quota count as free."""

    if billing_name == "PRO":
        _subscribe("member")
    if billing_name != "GOLD":
        assert local_billing.user_tier("member") == billing_name
        assert qm.resolve_billing_tier("member") == quota_tier
        return

    # The current membership enum rejects unknown names before quota resolution.
    class Engine:
        def user_tier(self, user_id: str) -> str:
            assert user_id == "member"
            return billing_name

    monkeypatch.setattr(billing_routes, "_get_engine", Engine)
    assert qm.resolve_billing_tier("member") == quota_tier


def test_unmapped_legacy_membership_receives_no_paid_quota(quota_app: FastAPI) -> None:
    """A stored legacy name is rejected by billing before quota name mapping."""
    _subscribe("legacy")
    connection = billing_routes.billing_engine()._store._conn
    with connection:
        result = connection.execute(
            "UPDATE subscriptions SET tier = 'GOLD' WHERE user_id = ?", ("legacy",)
        )
        assert result.rowcount == 1
    with pytest.raises(BillingProviderError, match="explicit legacy-plan mapping"):
        qm.resolve_billing_tier("legacy")
    limit = qm.TIER_QUOTAS["free"]
    _consume(quota_app.state.shared_counters, "legacy", limit)
    denied = TestClient(quota_app).get(_AUTHED_PATH, headers=_bearer("legacy"))
    assert denied.status_code == 429
    assert denied.json()["tier"] == "free"
    assert denied.json()["limit"] == limit
