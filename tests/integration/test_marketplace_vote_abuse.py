# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Marketplace Vote-Abuse Transport Throttle Tests
"""Transport-level abuse control for the review helpful-vote surface.

Pins the per-IP rate limiter wired in ``server.py`` over BOTH helpful-vote
route families — the native ``/api/v1/marketplace/reviews/`` (which also
dedups per user in the domain) and the contract-locked
``/api/v3/marketplace/reviews/`` compat mirror (whose ONLY abuse control is
this throttle): the shared single budget across the two prefixes, the 429
with ``Retry-After`` once exhausted, enforcement BEFORE authentication (an
unauthenticated flood cannot bypass it), the ``FLUCTARA_VOTE_RATE_LIMIT_*``
environment overrides, and that marketplace routes outside the ``/reviews/``
prefixes are never throttled by it. Domain-level dedup semantics live in
``test_marketplace_routes.py``; this file owns only the transport throttle.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.server import create_app


def _limited_client(monkeypatch: pytest.MonkeyPatch, limit: int = 3) -> TestClient:
    """A client against a fresh app whose vote throttle allows ``limit`` hits.

    Fresh ``create_app()`` per test means fresh limiter buckets, so tests are
    deterministic. No token is set: the limiter sits OUTSIDE AuthMiddleware,
    so it counts (and blocks) anonymous hits too — each request below lands
    as 401 or 404, which is irrelevant to the budget accounting under test.
    """
    monkeypatch.setenv("FLUCTARA_VOTE_RATE_LIMIT_REQUESTS", str(limit))
    monkeypatch.setenv("FLUCTARA_VOTE_RATE_LIMIT_WINDOW_SECONDS", "60")
    return TestClient(create_app())


def test_vote_route_throttles_with_retry_after(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _limited_client(monkeypatch, limit=3)
    for _ in range(3):
        r = client.post("/api/v1/marketplace/reviews/any/helpful")
        assert r.status_code != 429
        assert r.headers["X-RateLimit-Limit"] == "3"
    blocked = client.post("/api/v1/marketplace/reviews/any/helpful")
    assert blocked.status_code == 429
    assert blocked.json() == {"detail": "Rate limit exceeded"}
    assert int(blocked.headers["Retry-After"]) >= 1


def test_native_and_compat_vote_routes_share_one_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """v1 and v3 helpful votes are ONE abuse surface — one per-IP budget."""
    client = _limited_client(monkeypatch, limit=2)
    assert client.post("/api/v1/marketplace/reviews/a/helpful").status_code != 429
    assert client.post("/api/v3/marketplace/reviews/b/helpful").status_code != 429
    # The budget is spent across BOTH families, so either one is now blocked.
    assert client.post("/api/v3/marketplace/reviews/c/helpful").status_code == 429
    assert client.post("/api/v1/marketplace/reviews/d/helpful").status_code == 429


def test_throttle_fires_before_authentication(monkeypatch: pytest.MonkeyPatch) -> None:
    """An anonymous flood is blocked by the throttle, not laundered into 401s."""
    client = _limited_client(monkeypatch, limit=1)
    # First anonymous hit passes the limiter and dies in AuthMiddleware (401)…
    assert client.post("/api/v1/marketplace/reviews/x/helpful").status_code == 401
    # …the second is already cut at the transport layer.
    assert client.post("/api/v1/marketplace/reviews/x/helpful").status_code == 429


def test_other_marketplace_routes_are_not_vote_throttled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _limited_client(monkeypatch, limit=1)
    # Exhaust the vote budget entirely.
    client.post("/api/v1/marketplace/reviews/x/helpful")
    assert client.post("/api/v1/marketplace/reviews/x/helpful").status_code == 429
    # Catalogue reads outside /reviews/ never hit this limiter (401 = it was
    # passed through to auth, not throttled).
    assert client.get("/api/v1/marketplace/plugins").status_code == 401
    assert client.get("/api/v3/marketplace/plugins/p").status_code == 401
