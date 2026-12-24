# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Guards and router read one address
"""A guard must judge the address the router matches.

``request.url`` drops tabs and line breaks, the router keeps them. A route with a parameter beside
an exempt address would therefore answer a request that its guard takes for the exempt one. Each
test puts such a route behind the production guard and asks for the exempt address with a break.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException

from fluctara.api.v1.purchase_pages import purchase_http_error
from fluctara.middleware.auth import AuthMiddleware
from fluctara.middleware.input_validator import InputValidatorMiddleware
from fluctara.middleware.quota_manager import QuotaManagerMiddleware, anonymous_key
from fluctara.middleware.rate_limiter import RateLimiterMiddleware, RateLimitPolicy
from fluctara.middleware.security_headers import CSP_HEADER, SecurityHeadersMiddleware
from fluctara.middleware.shared_counters import SqliteSharedCounterStore
from fluctara.server import _AUTH_SECRET

BREAKS = pytest.mark.parametrize("mark", ["%09", "%0A", "%0D"], ids=["tab", "line-feed", "return"])


def _app(parent: str) -> FastAPI:
    """Serve one route whose last segment accepts any text."""
    app = FastAPI()

    @app.api_route(f"{parent}/{{name}}", methods=["GET", "POST"])
    def named(name: str) -> dict[str, str]:
        """Return the segment exactly as the router read it."""
        return {"name": name}

    return app


@BREAKS
def test_the_login_is_not_skipped(mark: str) -> None:
    """Only the public address itself is served without an account."""
    app = _app("/api/v1/onboarding")
    app.add_middleware(AuthMiddleware, secret=_AUTH_SECRET)
    with TestClient(app) as client:
        assert client.get("/api/v1/onboarding/goals").json() == {"name": "goals"}
        assert client.get(f"/api/v1/onboarding/goal{mark}s").status_code == 401


@BREAKS
def test_the_rate_limit_is_not_skipped(mark: str) -> None:
    """Only the excluded address itself stays outside the budget."""
    app = _app("/api")
    policy = RateLimitPolicy(
        requests_per_window=1,
        window_seconds=60,
        path_prefix="/api/",
        excluded_paths=frozenset({"/api/free"}),
    )
    app.add_middleware(RateLimiterMiddleware, policies=(policy,))
    with TestClient(app) as client:
        assert [client.get("/api/free").status_code for _ in range(3)] == [200, 200, 200]
        address = f"/api/fr{mark}ee"
        assert [client.get(address).status_code for _ in range(2)] == [200, 429]


@BREAKS
def test_the_daily_quota_is_not_skipped(mark: str, tmp_path: Path) -> None:
    """Only the exempt address itself is left out of the daily count."""
    store = SqliteSharedCounterStore(tmp_path / "quota.db")
    app = _app("")
    app.add_middleware(QuotaManagerMiddleware, counter_store=store)
    with TestClient(app) as client:
        assert client.get("/live").status_code == 200
        assert client.get(f"/li{mark}ve").status_code == 200
    counted = store.increment_quota(
        subject_key=anonymous_key("testclient"), bucket="_total", window_seconds=86400
    )
    assert counted == 2


@BREAKS
def test_the_larger_upload_limit_is_not_reached(mark: str) -> None:
    """Only the archive address itself may send more than the ordinary body limit."""
    app = _app("/api")
    app.add_middleware(
        InputValidatorMiddleware, max_body_bytes=8, streamed_zip_paths={"/api/archive": 64}
    )
    headers = {"content-type": "application/zip"}
    with TestClient(app) as client:
        assert client.post("/api/archive", content=b"0" * 32, headers=headers).status_code == 200
        refused = client.post(f"/api/arch{mark}ive", content=b"0" * 32, headers=headers)
    assert refused.status_code == 413


@BREAKS
def test_the_relaxed_page_policy_is_not_borrowed(mark: str) -> None:
    """Only the documentation itself may load scripts from the content network."""
    app = _app("")
    app.add_middleware(SecurityHeadersMiddleware)
    with TestClient(app) as client:
        strict = client.get("/other").headers[CSP_HEADER]
        assert client.get("/docs/more").headers[CSP_HEADER] != strict
        assert client.get(f"/do{mark}cs").headers[CSP_HEADER] == strict


@BREAKS
def test_the_checkout_error_page_belongs_to_the_checkout(mark: str) -> None:
    """Another address answers its errors as data, not as the checkout page."""
    app = FastAPI()
    app.exception_handler(HTTPException)(purchase_http_error)
    with TestClient(app) as client:
        page = client.post("/api/v1/public-purchases/checkout")
        assert "Checkout unavailable" in page.text
        other = client.post(f"/api/v1/public-purchases/check{mark}out")
    assert other.status_code == 404
    assert other.json() == {"detail": "Not Found"}
