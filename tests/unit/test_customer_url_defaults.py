# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Default customer-facing URLs lead to pages that exist
"""Default checkout, access and download URLs resolve to a served page or route.

The access and success defaults once pointed at website pages that were never built, so an
unconfigured deployment emailed and redirected customers to 404 pages.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

import pytest
from starlette.routing import Match

from fluctara.api.v1 import purchase_access, purchase_pages, withdrawal_pages
from fluctara.billing.provider_contracts import DEFAULT_POLAR_RETURN_URL, DEFAULT_POLAR_SUCCESS_URL
from fluctara.billing.stripe_provider import DEFAULT_STRIPE_CANCEL_URL, DEFAULT_STRIPE_SUCCESS_URL
from fluctara.config import (
    DEFAULT_CORS_ORIGINS,
    app_base_url,
    commerce_checkout_return_url,
    commerce_checkout_success_url,
    commerce_purchase_access_url,
    commerce_purchase_download_url,
    commerce_withdrawal_url,
)

_SITE = Path(__file__).resolve().parents[2] / "docs" / "site"
_TOKEN = "a" * 43


@pytest.fixture(autouse=True)
def _unset_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    """Read the code defaults, not a developer's environment."""
    for name in (
        "FLUCTARA_COMMERCE_PURCHASE_ACCESS_URL",
        "FLUCTARA_COMMERCE_CHECKOUT_SUCCESS_URL",
        "FLUCTARA_COMMERCE_CHECKOUT_RETURN_URL",
        "FLUCTARA_COMMERCE_PURCHASE_DOWNLOAD_URL",
    ):
        monkeypatch.delenv(name, raising=False)


def _served_by_api(url: str) -> bool:
    """Return whether a GET for ``url``'s path fully matches a purchase page or access route."""
    scope = {"type": "http", "method": "GET", "path": urlsplit(url).path}
    routes = [
        *purchase_pages.router.routes,
        *purchase_access.router.routes,
        *withdrawal_pages.router.routes,
    ]
    return any(route.matches(scope)[0] is Match.FULL for route in routes)


def test_emailed_access_link_reaches_the_exchange_route() -> None:
    """An emailed link (directory plus token) is handled by the access-link exchange."""
    assert urlsplit(commerce_purchase_access_url()).netloc == urlsplit(app_base_url()).netloc
    assert _served_by_api(commerce_purchase_access_url() + _TOKEN)


def test_download_ticket_reaches_the_download_route() -> None:
    """A download ticket URL is handled by the download route."""
    assert _served_by_api(commerce_purchase_download_url() + _TOKEN)


def test_the_emailed_withdrawal_address_reaches_the_form() -> None:
    """The address that a purchase message names is handled by the withdrawal form."""
    assert _served_by_api(commerce_withdrawal_url())


def test_checkout_success_redirect_reaches_the_confirmation_page() -> None:
    """Polar's success redirect lands on the confirmation page with the checkout placeholder."""
    url = commerce_checkout_success_url()
    assert "{CHECKOUT_ID}" in url
    assert urlsplit(url).netloc == urlsplit(app_base_url()).netloc
    assert _served_by_api(url)


def test_customer_urls_follow_the_configured_app_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every customer-facing default moves with the app origin, so one host serves the journey."""
    monkeypatch.setenv("FLUCTARA_APP_BASE_URL", "https://app.example.test/")
    for url in (
        commerce_purchase_access_url(),
        commerce_purchase_download_url(),
        commerce_checkout_success_url(),
        commerce_withdrawal_url(),
    ):
        assert url.startswith("https://app.example.test/api/v1/public-purchases/")


def test_checkout_return_url_is_a_built_website_page() -> None:
    """The cancel return URL names a directory the public website contains, without a redirect."""
    url = urlsplit(commerce_checkout_return_url())
    assert url.netloc == "fluctara.com"
    assert url.path.endswith("/")
    assert (_SITE / url.path.strip("/") / "index.html").is_file()


def test_unknown_path_is_not_reported_as_served() -> None:
    """The matcher rejects a path no purchase route declares."""
    assert not _served_by_api("https://api.fluctara.com/purchase/access/" + _TOKEN)


def test_membership_checkout_defaults_return_to_the_app_membership_page() -> None:
    """Both subscription providers return to the app's membership screen, never a missing page."""
    for url in (
        DEFAULT_POLAR_SUCCESS_URL,
        DEFAULT_POLAR_RETURN_URL,
        DEFAULT_STRIPE_SUCCESS_URL,
        DEFAULT_STRIPE_CANCEL_URL,
    ):
        parts = urlsplit(url)
        assert (parts.scheme, parts.netloc, parts.path) == (
            "https",
            "app.fluctara.com",
            "/membership",
        )


def test_default_cors_origins_are_https_only() -> None:
    """Credentialed CORS is never granted to a plain-HTTP origin by default."""
    assert all(origin.startswith("https://") for origin in DEFAULT_CORS_ORIGINS)
