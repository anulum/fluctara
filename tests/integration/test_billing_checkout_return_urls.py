# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Subscription checkout return URLs stay on the app origin
"""POST /api/v1/billing/checkout/session only accepts return URLs on the app origin.

The request's ``success_url`` and ``cancel_url`` were passed to Polar or Stripe unchecked, so a
checkout link created by any account could send the payer to an arbitrary site after payment.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import billing as billing_mod
from fluctara.billing.subscriptions import SubscriptionBilling
from fluctara.config import app_base_url
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_SESSION = "/api/v1/billing/checkout/session"
_HEADERS = {"Authorization": f"Bearer {create_token('alice', _AUTH_SECRET)}"}


@pytest.fixture(scope="module")
def api() -> TestClient:
    """Return a client for the full application."""
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def _isolated_billing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """Give each test a fresh demo billing engine and the default app origin."""
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("FLUCTARA_APP_BASE_URL", raising=False)
    billing_mod._engine = SubscriptionBilling()
    yield
    billing_mod._engine = None


def _checkout(api: TestClient, **urls: str) -> Any:
    """Request a monthly Pro checkout with the given return URLs."""
    return api.post(_SESSION, headers=_HEADERS, json={"tier": "PRO", "interval": "monthly", **urls})


def test_omitted_return_urls_use_the_provider_defaults(api: TestClient) -> None:
    """Without return URLs the checkout is created and the engine receives empty values."""
    engine = billing_mod._engine
    assert engine is not None
    with patch.object(
        engine, "create_checkout_session", wraps=engine.create_checkout_session
    ) as spy:
        assert _checkout(api).status_code == 200
    assert spy.call_args.kwargs["success_url"] == ""
    assert spy.call_args.kwargs["cancel_url"] == ""


def test_app_origin_return_urls_reach_the_provider(api: TestClient) -> None:
    """Return URLs on the app origin are passed on unchanged."""
    engine = billing_mod._engine
    assert engine is not None
    success = "https://app.fluctara.com/membership?checkout=success"
    cancel = "https://app.fluctara.com/membership?checkout=canceled"
    with patch.object(
        engine, "create_checkout_session", wraps=engine.create_checkout_session
    ) as spy:
        assert _checkout(api, success_url=success, cancel_url=cancel).status_code == 200
    assert spy.call_args.kwargs["success_url"] == success
    assert spy.call_args.kwargs["cancel_url"] == cancel


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/phish",
        "http://app.fluctara.com/membership",
        "https://app.fluctara.com.evil.example/membership",
        "https://user@app.fluctara.com/membership",
        "https://app.fluctara.com\\@evil.example/",
        "https://app.fluctara.com:8443/membership",
        "//evil.example/membership",
        "/membership",
        "javascript:alert(1)",
    ],
)
@pytest.mark.parametrize("field", ["success_url", "cancel_url"])
def test_return_urls_off_the_app_origin_are_refused(api: TestClient, field: str, url: str) -> None:
    """Another host, scheme, port, user information or a relative URL is a 422."""
    engine = billing_mod._engine
    assert engine is not None
    with patch.object(engine, "create_checkout_session") as spy:
        response = _checkout(api, **{field: url})
    assert response.status_code == 422
    assert "app origin" in response.text
    spy.assert_not_called()


def test_overlong_return_url_is_refused(api: TestClient) -> None:
    """A return URL beyond 2048 characters is refused before validation of its origin."""
    long_url = "https://app.fluctara.com/" + "a" * 2048
    assert _checkout(api, success_url=long_url).status_code == 422


def test_configured_app_origin_is_the_one_accepted(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A development app origin replaces the production one."""
    monkeypatch.setenv("FLUCTARA_APP_BASE_URL", "http://localhost:3000/")
    assert app_base_url() == "http://localhost:3000"
    assert _checkout(api, success_url="http://localhost:3000/membership").status_code == 200
    assert _checkout(api, success_url="https://app.fluctara.com/membership").status_code == 422


def test_app_base_url_default() -> None:
    """The app origin defaults to the production app host."""
    assert app_base_url() == "https://app.fluctara.com"
