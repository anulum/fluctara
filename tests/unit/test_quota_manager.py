# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Quota Manager Middleware
"""Unit tests for the per-user quota middleware's memory-eviction sweep."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response

from fluctara.billing.listening_store import ListeningStore
from fluctara.contracts.ambient_playback import AMBIENT_CHUNK_PATH
from fluctara.middleware import auth as auth_module
from fluctara.middleware import quota_manager as qm
from fluctara.middleware.auth import AuthMiddleware
from fluctara.middleware.quota_manager import LISTENING_ADMISSION_HEADER, QuotaManagerMiddleware
from fluctara.middleware.shared_counters import SqliteSharedCounterStore
from fluctara.platform.auth import create_token
from fluctara.platform.membership import Tier
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.sleep.tmr import SLEEP_AUDIO_RENDER_PATH


def test_sweep_evicts_stale_users(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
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
    monkeypatch.setitem(qm.TIER_QUOTAS, "free", 2)
    shared_store = SqliteSharedCounterStore(tmp_path / "quota_shared.db")
    try:
        shared_app = FastAPI()
        shared_app.add_middleware(QuotaManagerMiddleware, counter_store=shared_store)

        @shared_app.get("/ping")
        async def _shared_ping() -> dict[str, bool]:
            return {"ok": True}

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
        captured_mw: list[QuotaManagerMiddleware] = []
        orig_init = QuotaManagerMiddleware.__init__

        def _capture_mw(self: QuotaManagerMiddleware, *args: Any, **kwargs: Any) -> None:
            orig_init(self, *args, **kwargs)
            captured_mw.append(self)

        monkeypatch.setattr(QuotaManagerMiddleware, "__init__", _capture_mw)
        listen_app.add_middleware(QuotaManagerMiddleware, default_tier="premium")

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
                request.app.state.listening_store = object()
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
            assert captured_mw[0]._counters["ambient-u"]["_total"] == 0
            assert (
                tc.post(AMBIENT_CHUNK_PATH, headers={"x-test-user": "ambient-u"}).status_code == 200
            )
            assert captured_mw[0]._counters["ambient-u"]["_total"] == 1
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
            assert captured_mw[0]._counters["other-u"]["_total"] == 1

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
            assert captured_mw[0]._counters["sleep-u"]["_total"] == 1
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
            assert captured_mw[0]._counters["other-sleep"]["_total"] == 1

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
            assert captured_mw[0]._counters["broken-amb"]["_total"] == 1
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
            assert captured_mw[0]._counters["broken-slp"]["_total"] == 1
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

    def test_quota_is_metered_per_authenticated_user(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Each authenticated account tracks its own daily request quota independently."""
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
        """Enterprise accounts receive their higher tier budget instead of the free cap."""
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
    """First-day host uptime still enforces key eviction, full 24-hour windows and inline sweeps."""
    clock = [50.0]
    monkeypatch.setattr("fluctara.middleware.quota_manager.time.monotonic", lambda: clock[0])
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
    assert middleware
    mw = middleware[0]
    # Even at monotonic=50 s (< 86,400 s), every seen client is tracked and evicted past the cap.
    assert len(mw._reset_times) <= 3
    assert len(mw._counters) <= 3
    assert set(mw._counters) == set(mw._reset_times)

    # A budget exhausted shortly before 86,400 s uptime must NOT reset when uptime crosses 86,400 s.
    monkeypatch.setitem(qm.TIER_QUOTAS, "free", 1)
    window_app = FastAPI()
    window_mw: list[QuotaManagerMiddleware] = []

    def capture_window(self: QuotaManagerMiddleware, *args: Any, **kwargs: Any) -> None:
        original(self, *args, **kwargs)
        window_mw.append(self)

    monkeypatch.setattr(QuotaManagerMiddleware, "__init__", capture_window)
    window_app.add_middleware(QuotaManagerMiddleware)

    @window_app.get("/ping")
    async def window_ping() -> dict[str, bool]:
        return {"ok": True}

    clock[0] = 86_390.0
    client_a = TestClient(window_app, client=("198.51.100.10", 1))
    assert client_a.get("/ping").status_code == 200
    clock[0] = 86_395.0
    assert client_a.get("/ping").status_code == 429
    # Only 20 s elapsed since first sight: crossing monotonic=86,400 s must keep the refusal.
    clock[0] = 86_410.0
    assert client_a.get("/ping").status_code == 429
    # After a full 86,400 s window from first sight, the client's budget resets cleanly.
    clock[0] = 86_390.0 + 86_401.0
    assert client_a.get("/ping").status_code == 200

    # Advancing monotonic past 2 * day_seconds triggers the inline dispatch sweep.
    clock[0] += window_mw[0]._day_seconds * 3
    assert TestClient(window_app, client=("198.51.100.11", 2)).get("/ping").status_code == 200
    assert "anonymous:198.51.100.10" not in window_mw[0]._reset_times
    assert "anonymous:198.51.100.10" not in window_mw[0]._counters
    assert "anonymous:198.51.100.11" in window_mw[0]._reset_times


class TestPaidTierQuota:
    """Paid members get their tier's budget; billing is asked only past the default budget."""

    def test_paid_member_is_served_up_to_the_paid_budget(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Billing is read once, after the free budget, and the answer is reused."""
        monkeypatch.setitem(qm.TIER_QUOTAS, "free", 2)
        monkeypatch.setitem(qm.TIER_QUOTAS, "pro", 4)
        calls: list[str] = []

        def resolver(user_id: str) -> str:
            calls.append(user_id)
            return "pro" if user_id == "paid" else "free"

        monkeypatch.setattr(qm, "resolve_billing_tier", resolver)
        client = TestClient(create_app())

        paid = _bearer("paid")
        statuses = [client.get(_AUTHED_PATH, headers=paid).status_code for _ in range(5)]
        assert statuses == [404, 404, 404, 404, 429]
        refused = client.get(_AUTHED_PATH, headers=paid).json()
        assert (refused["tier"], refused["limit"]) == ("pro", 4)
        assert calls == ["paid"]

        free = _bearer("free-member")
        statuses = [client.get(_AUTHED_PATH, headers=free).status_code for _ in range(4)]
        assert statuses == [404, 404, 429, 429]
        assert calls == ["paid", "free-member"]

    def test_billing_failure_keeps_the_default_budget_uncached(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """When billing cannot answer, the default budget applies and billing is asked again."""
        monkeypatch.setitem(qm.TIER_QUOTAS, "free", 1)
        calls: list[str] = []

        def failing(user_id: str) -> str:
            calls.append(user_id)
            raise RuntimeError("billing store unavailable")

        monkeypatch.setattr(qm, "resolve_billing_tier", failing)
        client = TestClient(create_app())
        monkeypatch.setattr(qm.logger, "handlers", [*qm.logger.handlers, caplog.handler])
        monkeypatch.setattr(qm.logger, "level", 0)

        alice = _bearer("alice")
        assert [client.get(_AUTHED_PATH, headers=alice).status_code for _ in range(3)] == [
            404,
            429,
            429,
        ]
        assert calls == ["alice", "alice"]
        assert "quota tier lookup failed; the default tier applies" in caplog.text

    def test_resource_budget_follows_the_paid_tier(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A paid member's resource budget is its tier's, not the free one."""
        monkeypatch.setitem(qm.RESOURCE_QUOTAS["free"], "sessions", 1)
        monkeypatch.setitem(qm.RESOURCE_QUOTAS["pro"], "sessions", 3)
        monkeypatch.setattr(qm, "resolve_billing_tier", lambda user_id: "pro")
        client = TestClient(create_app())
        paid = _bearer("paid")
        path = "/api/v1/sessions/zzz-nonexistent"
        assert [client.get(path, headers=paid).status_code for _ in range(4)] == [
            404,
            404,
            404,
            429,
        ]


def test_default_tier_answer_is_rechecked_and_paid_answer_kept_for_a_minute() -> None:
    """A free answer expires after 300 s; a paid one is reused for 60 s, then asked again."""
    answers = iter(["free", "premium", "premium"])
    calls: list[str] = []

    def resolver(user_id: str) -> str:
        calls.append(user_id)
        return next(answers)

    mw = QuotaManagerMiddleware(FastAPI(), tier_resolver=resolver)
    start = 1_000.0
    assert asyncio.run(mw._effective_tier("u", start)) == "free"
    assert (
        asyncio.run(mw._effective_tier("u", start + qm.DEFAULT_TIER_RECHECK_SECONDS - 1)) == "free"
    )
    assert calls == ["u"]
    assert (
        asyncio.run(mw._effective_tier("u", start + qm.DEFAULT_TIER_RECHECK_SECONDS + 1))
        == "premium"
    )
    paid_at = start + qm.DEFAULT_TIER_RECHECK_SECONDS + 1
    assert asyncio.run(mw._effective_tier("u", paid_at + qm.PAID_TIER_RECHECK_SECONDS - 1)) == (
        "premium"
    )
    assert calls == ["u", "u"]
    assert asyncio.run(mw._effective_tier("u", paid_at + qm.PAID_TIER_RECHECK_SECONDS + 1)) == (
        "premium"
    )
    assert calls == ["u", "u", "u"]


def test_a_revoked_paid_tier_loses_its_budget_within_a_minute() -> None:
    """A subscription refunded after its paid answer is seen as free on the next recheck."""
    answers = iter(["pro", "free"])

    def resolver(_user_id: str) -> str:
        return next(answers)

    mw = QuotaManagerMiddleware(FastAPI(), tier_resolver=resolver)
    assert asyncio.run(mw._effective_tier("u", 1_000.0)) == "pro"
    assert asyncio.run(mw._effective_tier("u", 1_000.0 + qm.PAID_TIER_RECHECK_SECONDS + 1)) == (
        "free"
    )
    assert qm.PAID_TIER_RECHECK_SECONDS <= 60.0


def test_resolved_tiers_are_dropped_with_their_counters() -> None:
    """Daily reset, the stale sweep and eviction forget the resolved tier too."""
    mw = QuotaManagerMiddleware(FastAPI())
    mw._day_seconds = 0
    mw._resolved_tiers["reset"] = ("pro", 0.0)
    mw._reset_times["reset"] = 0.0
    mw._maybe_reset("reset")
    assert "reset" not in mw._resolved_tiers

    mw._day_seconds = 86_400
    mw._reset_times["stale"] = 0.0
    mw._resolved_tiers["stale"] = ("pro", 0.0)
    mw._sweep(10_000_000.0)
    assert "stale" not in mw._resolved_tiers


def test_eviction_forgets_resolved_tiers(monkeypatch: pytest.MonkeyPatch) -> None:
    """An evicted key leaves no resolved tier behind."""
    monkeypatch.setattr(qm, "MAX_TRACKED_KEYS", 10)
    mw = QuotaManagerMiddleware(FastAPI())
    for index in range(11):
        mw._reset_times[f"k{index}"] = float(index)
        mw._resolved_tiers[f"k{index}"] = ("pro", 0.0)
    mw._evict_oldest()
    assert set(mw._resolved_tiers) == set(mw._reset_times)


@pytest.mark.parametrize(
    ("billing_name", "quota_tier"), [("PRO", "pro"), ("FREE", "free"), ("GOLD", "free")]
)
def test_resolve_billing_tier_maps_billing_names(
    monkeypatch: pytest.MonkeyPatch, billing_name: str, quota_tier: str
) -> None:
    """The billing tier name maps to a quota tier; names without a quota count as free."""
    from fluctara.api.v1 import billing as billing_routes

    class Engine:
        def user_tier(self, user_id: str) -> str:
            assert user_id == "member"
            return billing_name

    monkeypatch.setattr(billing_routes, "_get_engine", Engine)
    assert qm.resolve_billing_tier("member") == quota_tier
