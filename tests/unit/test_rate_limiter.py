# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Rate Limiter

from __future__ import annotations

from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.middleware.rate_limiter import RateLimiterMiddleware, client_network


def _make_app(
    max_requests: int = 5,
    global_max_requests: int | None = None,
    prefix: str | tuple[str, ...] | None = None,
    exact_paths: frozenset[str] | None = None,
    methods: frozenset[str] | None = None,
    trusted_proxies: frozenset[str] | None = None,
) -> FastAPI:
    app = FastAPI()
    app.add_middleware(
        RateLimiterMiddleware,
        requests_per_window=max_requests,
        global_requests_per_window=global_max_requests,
        window_seconds=60,
        path_prefix=prefix,
        exact_paths=exact_paths,
        methods=methods,
        trusted_proxies=trusted_proxies,
    )

    @app.get("/test")
    async def test_route() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/other")
    async def other_route() -> Any:
        return {"ok": True}

    @app.get("/free")
    async def free_route() -> Any:
        return {"ok": True}

    @app.post("/test")
    async def post_test_route() -> dict[str, bool]:
        return {"ok": True}

    return app


def test_allows_under_limit() -> None:
    client = TestClient(_make_app(max_requests=5))
    for _ in range(5):
        resp = client.get("/test")
        assert resp.status_code == 200


def test_blocks_over_limit() -> None:
    client = TestClient(_make_app(max_requests=3))
    for _ in range(3):
        client.get("/test")
    resp = client.get("/test")
    assert resp.status_code == 429
    assert "Rate limit" in resp.json()["detail"]


def test_retry_after_header() -> None:
    client = TestClient(_make_app(max_requests=1))
    client.get("/test")
    resp = client.get("/test")
    assert resp.status_code == 429
    assert "Retry-After" in resp.headers


def test_rate_limit_headers_present() -> None:
    client = TestClient(_make_app(max_requests=10))
    resp = client.get("/test")
    assert "X-RateLimit-Limit" in resp.headers
    assert resp.headers["X-RateLimit-Limit"] == "10"
    assert "X-RateLimit-Remaining" in resp.headers


def test_aggregate_budget_is_shared_across_client_ips() -> None:
    app = _make_app(
        max_requests=10,
        global_max_requests=2,
        trusted_proxies=frozenset({"testclient"}),
    )
    client = TestClient(app)

    assert client.get("/test", headers={"X-Forwarded-For": "1.2.3.4"}).status_code == 200
    second = client.get("/test", headers={"X-Forwarded-For": "5.6.7.8"})
    blocked = client.get("/test", headers={"X-Forwarded-For": "9.10.11.12"})

    assert second.status_code == 200
    assert second.headers["X-RateLimit-Global-Limit"] == "2"
    assert second.headers["X-RateLimit-Global-Remaining"] == "0"
    assert blocked.status_code == 429
    assert blocked.headers["X-RateLimit-Scope"] == "global"


def test_client_budget_reports_client_scope_before_aggregate_scope() -> None:
    app = _make_app(max_requests=1, global_max_requests=10)
    client = TestClient(app)
    assert client.get("/test").status_code == 200

    blocked = client.get("/test")

    assert blocked.status_code == 429
    assert blocked.headers["X-RateLimit-Scope"] == "client"


def test_prefix_filter_only_matches() -> None:
    client = TestClient(_make_app(max_requests=2, prefix="/test"))
    for _ in range(2):
        client.get("/test")
    # /test should be blocked
    resp = client.get("/test")
    assert resp.status_code == 429
    # /other should still work
    resp = client.get("/other")
    assert resp.status_code == 200


def test_tuple_prefix_shares_one_budget_across_prefixes() -> None:
    """A tuple prefix limits every listed family from ONE shared per-IP budget."""
    client = TestClient(_make_app(max_requests=2, prefix=("/test", "/other")))
    # One hit on each family exhausts the shared budget of 2...
    assert client.get("/test").status_code == 200
    assert client.get("/other").status_code == 200
    # ...so the third hit is blocked on EITHER family.
    assert client.get("/test").status_code == 429
    assert client.get("/other").status_code == 429
    # A path outside every listed prefix is never throttled.
    assert client.get("/free").status_code == 200


def test_exact_paths_do_not_throttle_descendants_or_other_methods() -> None:
    client = TestClient(
        _make_app(
            max_requests=1,
            exact_paths=frozenset({"/test"}),
            methods=frozenset({"POST"}),
        )
    )

    assert client.get("/test").status_code == 200
    assert client.post("/test").status_code == 200
    assert client.post("/test").status_code == 429
    assert client.get("/other").status_code == 200


def test_ignores_xff_from_untrusted_client() -> None:
    """X-Forwarded-For from non-trusted IP must be ignored."""
    app = _make_app(max_requests=2, trusted_proxies=frozenset({"10.0.0.1"}))
    client = TestClient(app)
    # Spoofed header — direct client is testclient (not 10.0.0.1), so XFF is ignored
    for _ in range(2):
        client.get("/test", headers={"X-Forwarded-For": "1.2.3.4"})
    resp = client.get("/test", headers={"X-Forwarded-For": "5.6.7.8"})
    # Should be rate-limited on REAL IP, not the spoofed ones
    assert resp.status_code == 429


def test_trusts_xff_from_trusted_proxy() -> None:
    """X-Forwarded-For from trusted proxy IP should be used for rate limiting."""
    # TestClient connects from 'testclient' host
    app = _make_app(max_requests=2, trusted_proxies=frozenset({"testclient"}))
    client = TestClient(app)
    # Same XFF IP — should rate-limit on 1.2.3.4
    for _ in range(2):
        client.get("/test", headers={"X-Forwarded-For": "1.2.3.4"})
    resp = client.get("/test", headers={"X-Forwarded-For": "1.2.3.4"})
    assert resp.status_code == 429
    # Different XFF IP — should NOT be rate-limited
    resp = client.get("/test", headers={"X-Forwarded-For": "5.6.7.8"})
    assert resp.status_code == 200


def test_no_trusted_proxies_ignores_xff() -> None:
    """With no trusted proxies configured, XFF should always be ignored."""
    app = _make_app(max_requests=2)
    client = TestClient(app)
    for _ in range(2):
        client.get("/test", headers={"X-Forwarded-For": "1.2.3.4"})
    # All requests come from same direct IP regardless of XFF
    resp = client.get("/test", headers={"X-Forwarded-For": "5.6.7.8"})
    assert resp.status_code == 429


def test_sweep_evicts_idle_ip_buckets() -> None:
    # Idle clients must not accumulate forever: a bucket whose only hits have
    # aged out of the window is dropped, so memory tracks active IPs.
    mw = RateLimiterMiddleware(FastAPI(), window_seconds=60)
    mw._buckets["idle"] = [0.0]  # an expired hit
    mw._buckets["active"] = [1000.0]  # a recent hit
    mw._sweep(now=1000.0)  # cutoff = 940
    assert "idle" not in mw._buckets
    assert "active" in mw._buckets


@pytest.mark.parametrize(
    ("host", "network"),
    [
        ("203.0.113.7", "203.0.113.7"),
        ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
        ("::ffff:198.51.100.4", "198.51.100.4"),
        ("testclient", "unknown"),
        (None, "unknown"),
    ],
)
def test_client_network_groups_ipv6_by_slash_64(host: str | None, network: str) -> None:
    """IPv4 per address, IPv6 per /64, mapped IPv4 as IPv4, anything else unknown."""
    assert client_network(host) == network


def test_ipv6_addresses_in_one_slash_64_share_a_client_budget() -> None:
    """Rotating addresses inside one /64 does not buy a fresh budget."""
    app = _make_app(max_requests=2)
    assert TestClient(app, client=("2001:db8:1:2::1", 1)).get("/test").status_code == 200
    assert TestClient(app, client=("2001:db8:1:2::2", 2)).get("/test").status_code == 200
    blocked = TestClient(app, client=("2001:db8:1:2::3", 3)).get("/test")
    assert blocked.status_code == 429
    assert blocked.headers["X-RateLimit-Scope"] == "client"
    assert TestClient(app, client=("2001:db8:1:3::1", 4)).get("/test").status_code == 200


def test_spoofed_leftmost_forwarded_hops_do_not_split_a_client() -> None:
    """Behind a trusted proxy the client is the nearest untrusted hop, not the leftmost."""
    app = _make_app(max_requests=2, trusted_proxies=frozenset({"testclient"}))
    client = TestClient(app)
    statuses = [
        client.get("/test", headers={"X-Forwarded-For": f"6.6.6.{index}, 1.2.3.4"}).status_code
        for index in range(3)
    ]
    assert statuses == [200, 200, 429]


def test_one_middleware_keeps_separate_budgets_per_policy() -> None:
    """The first matching policy is the only budget a request spends."""
    from fluctara.middleware.rate_limiter import RateLimitPolicy

    app = FastAPI()
    app.add_middleware(
        RateLimiterMiddleware,
        policies=(
            RateLimitPolicy(
                requests_per_window=1,
                window_seconds=60,
                path_prefix="/test",
                namespace="test",
            ),
            RateLimitPolicy(
                requests_per_window=5,
                window_seconds=60,
                path_prefix="/other",
                namespace="other",
            ),
        ),
    )

    @app.get("/test")
    async def test_route() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/other")
    async def other_route() -> dict[str, bool]:
        return {"ok": True}

    client = TestClient(app)
    assert client.get("/test").status_code == 200
    assert client.get("/test").status_code == 429
    assert client.get("/other").status_code == 200
    assert client.get("/other").headers["X-RateLimit-Limit"] == "5"


async def test_non_http_scope_passes_through_without_a_decision() -> None:
    """WebSocket and lifespan scopes are not rate-limited and are not read as HTTP."""
    from starlette.types import Receive, Scope, Send

    seen: list[str] = []

    async def inner(scope: Scope, receive: Receive, send: Send) -> None:
        del receive, send
        seen.append(str(scope["type"]))

    async def receive() -> dict[str, Any]:
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        del message

    middleware = RateLimiterMiddleware(inner, requests_per_window=1)
    await middleware(cast(Scope, {"type": "websocket"}), cast(Receive, receive), cast(Send, send))
    await middleware(cast(Scope, {"type": "lifespan"}), cast(Receive, receive), cast(Send, send))
    assert seen == ["websocket", "lifespan"]


def test_trusted_proxy_hops_are_skipped_from_the_right() -> None:
    """Hops that are trusted proxies are passed over; an all-proxy chain uses its first hop."""
    proxies = frozenset({"testclient", "10.0.0.2"})
    app = _make_app(max_requests=1, trusted_proxies=proxies)
    client = TestClient(app)
    assert client.get("/test", headers={"X-Forwarded-For": "1.2.3.4, 10.0.0.2"}).status_code == 200
    assert client.get("/test", headers={"X-Forwarded-For": "1.2.3.4"}).status_code == 429
    assert client.get("/test", headers={"X-Forwarded-For": "10.0.0.2"}).status_code == 200
    assert client.get("/test", headers={"X-Forwarded-For": " , ,"}).status_code == 200


def test_reset_clears_a_filled_process_local_window() -> None:
    """A filled window admits again after the process-local buckets are dropped."""
    app = _make_app(max_requests=1)
    client = TestClient(app)
    assert client.get("/test").status_code == 200
    assert client.get("/test").status_code == 429
    RateLimiterMiddleware.reset_all_local_buckets()
    assert client.get("/test").status_code == 200
