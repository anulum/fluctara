# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.middleware.rate_limiter import RateLimiterMiddleware


def _make_app(max_requests: int = 5, prefix: str | None = None) -> FastAPI:
    app = FastAPI()
    app.add_middleware(
        RateLimiterMiddleware,
        requests_per_window=max_requests,
        window_seconds=60,
        path_prefix=prefix,
    )

    @app.get("/test")
    async def test_route():
        return {"ok": True}

    @app.get("/other")
    async def other_route():
        return {"ok": True}

    return app


def test_allows_under_limit():
    client = TestClient(_make_app(max_requests=5))
    for _ in range(5):
        resp = client.get("/test")
        assert resp.status_code == 200


def test_blocks_over_limit():
    client = TestClient(_make_app(max_requests=3))
    for _ in range(3):
        client.get("/test")
    resp = client.get("/test")
    assert resp.status_code == 429
    assert "Rate limit" in resp.json()["detail"]


def test_retry_after_header():
    client = TestClient(_make_app(max_requests=1))
    client.get("/test")
    resp = client.get("/test")
    assert resp.status_code == 429
    assert "Retry-After" in resp.headers


def test_rate_limit_headers_present():
    client = TestClient(_make_app(max_requests=10))
    resp = client.get("/test")
    assert "X-RateLimit-Limit" in resp.headers
    assert resp.headers["X-RateLimit-Limit"] == "10"
    assert "X-RateLimit-Remaining" in resp.headers


def test_prefix_filter_only_matches():
    client = TestClient(_make_app(max_requests=2, prefix="/test"))
    for _ in range(2):
        client.get("/test")
    # /test should be blocked
    resp = client.get("/test")
    assert resp.status_code == 429
    # /other should still work
    resp = client.get("/other")
    assert resp.status_code == 200
