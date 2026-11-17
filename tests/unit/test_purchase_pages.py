# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Passwordless purchase vault page tests
"""Browser-facing cookie, redaction, error, and download redirect checks."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1 import purchase_access, purchase_pages
from fluctara.commerce.purchase_access import (
    PurchaseAccessError,
    PurchaseAccessGone,
    PurchaseAccessNotFound,
    PurchaseAccessUnavailable,
    PurchaseAccessWindowExpired,
)
from fluctara.contracts.purchase_access import (
    PurchaseAsset,
    PurchaseDownloadAuthorization,
    PurchaseSession,
)
from fluctara.middleware.observability import _safe_path

NOW = datetime(2026, 9, 4, tzinfo=UTC)
TOKEN = "a" * 43
SESSION_TOKEN = "b" * 43
ASSET = PurchaseAsset(
    asset_id="calm-track_mp3",
    artifact_sha256="c" * 64,
    byte_length=5_242_880,
    media_type="audio/mpeg",
)
SESSION = PurchaseSession(
    purchase_id="purchase-one",
    order_id="order-one",
    programme_id="calm",
    programme_version="2026-08-30",
    assets=(ASSET,),
    session_token=SESSION_TOKEN,
    expires_at=NOW + timedelta(minutes=30),
)


class StubAccess:
    def __init__(self, error: PurchaseAccessError | None = None) -> None:
        self.error = error
        self.calls: list[tuple[str, ...]] = []

    def exchange(self, merchant_id: str, token: str) -> PurchaseSession:
        self.calls.append(("exchange", merchant_id, token))
        if self.error:
            raise self.error
        return SESSION

    def session(self, merchant_id: str, token: str) -> PurchaseSession:
        self.calls.append(("session", merchant_id, token))
        if self.error:
            raise self.error
        return SESSION

    def authorize_download(
        self,
        merchant_id: str,
        token: str,
        asset_id: str,
    ) -> PurchaseDownloadAuthorization:
        self.calls.append(("download", merchant_id, token, asset_id))
        if self.error:
            raise self.error
        return PurchaseDownloadAuthorization(
            asset=ASSET,
            download_url="https://api.fluctara.test/api/v1/public-purchases/downloads/signed",
            expires_at=NOW + timedelta(minutes=5),
        )


def _client(access: StubAccess) -> TestClient:
    app = FastAPI()
    app.include_router(purchase_pages.router)
    app.dependency_overrides[purchase_access._merchant_id] = lambda: "fluctara"
    app.dependency_overrides[purchase_access._purchase_access] = lambda: access
    return TestClient(app)


def _cookie() -> dict[str, str]:
    return {"Cookie": f"{purchase_pages.SESSION_COOKIE}={SESSION_TOKEN}"}


def test_access_link_becomes_scoped_secure_cookie() -> None:
    access = StubAccess()
    response = _client(access).get(
        f"/api/v1/public-purchases/access-link/{TOKEN}",
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == purchase_pages.VAULT_PATH
    assert response.headers["referrer-policy"] == "no-referrer"
    cookie = response.headers["set-cookie"]
    assert purchase_pages.SESSION_COOKIE in cookie
    assert "HttpOnly" in cookie and "Secure" in cookie
    # Lax: the exchange is reached from a mail client, a cross-site navigation in
    # which browsers withhold Strict cookies from the redirect to the vault.
    assert "SameSite=lax" in cookie and "SameSite=strict" not in cookie
    assert f"Path={purchase_pages.VAULT_PATH}" in cookie
    assert TOKEN not in cookie
    assert access.calls == [("exchange", "fluctara", TOKEN)]


def test_vault_renders_only_session_assets_without_bearers() -> None:
    access = StubAccess()
    response = _client(access).get(purchase_pages.VAULT_PATH, headers=_cookie())

    assert response.status_code == 200
    assert "Calm Track Mp3" in response.text
    assert "5.0 MB" in response.text
    assert f"{purchase_pages.VAULT_PATH}/assets/{ASSET.asset_id}" in response.text
    assert TOKEN not in response.text and SESSION_TOKEN not in response.text
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-robots-tag"] == "noindex, nofollow, noarchive"
    assert access.calls == [("session", "fluctara", SESSION_TOKEN)]


def test_vault_download_creates_fresh_redirect() -> None:
    access = StubAccess()
    response = _client(access).post(
        f"{purchase_pages.VAULT_PATH}/assets/{ASSET.asset_id}",
        headers=_cookie(),
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"].endswith("/downloads/signed")
    assert response.headers["referrer-policy"] == "no-referrer"
    assert access.calls == [("download", "fluctara", SESSION_TOKEN, ASSET.asset_id)]


@pytest.mark.parametrize(
    ("error", "status", "message"),
    (
        (PurchaseAccessGone("gone"), 410, "expired"),
        (PurchaseAccessNotFound("missing"), 404, "not available"),
        (PurchaseAccessUnavailable("down"), 503, "temporarily unavailable"),
        (PurchaseAccessError("bad"), 400, "temporarily unavailable"),
    ),
)
def test_access_errors_are_bounded_html(
    error: PurchaseAccessError,
    status: int,
    message: str,
) -> None:
    response = _client(StubAccess(error)).get(
        f"/api/v1/public-purchases/access-link/{TOKEN}",
        follow_redirects=False,
    )
    assert response.status_code == status
    assert message in response.text
    assert str(error) not in response.text


def test_expired_purchase_window_does_not_offer_a_free_reissue() -> None:
    response = _client(StubAccess(PurchaseAccessWindowExpired("window has expired"))).get(
        f"/api/v1/public-purchases/access-link/{TOKEN}",
        follow_redirects=False,
    )

    assert response.status_code == 410
    assert "ninety-day download window has ended" in response.text
    assert "Purchase the programme again" in response.text
    assert "free reissue" not in response.text


def test_missing_or_short_vault_cookie_is_not_forwarded() -> None:
    access = StubAccess()
    client = _client(access)
    assert client.get(purchase_pages.VAULT_PATH).status_code == 404
    response = client.get(
        purchase_pages.VAULT_PATH,
        headers={"Cookie": "__Secure-fluctara-purchase-session=x"},
    )
    assert response.status_code == 404
    assert access.calls == []


def test_vault_and_download_forward_domain_errors() -> None:
    access = StubAccess(PurchaseAccessGone("gone"))
    client = _client(access)
    assert client.get(purchase_pages.VAULT_PATH, headers=_cookie()).status_code == 410
    assert (
        client.post(
            f"{purchase_pages.VAULT_PATH}/assets/{ASSET.asset_id}",
            headers=_cookie(),
        ).status_code
        == 410
    )


def test_confirmation_is_informational_and_non_cacheable() -> None:
    response = _client(StubAccess()).get(
        "/api/v1/public-purchases/confirmation?checkout_id=not-reflected"
    )
    assert response.status_code == 200
    assert "signed payment event" in response.text
    assert "not-reflected" not in response.text
    assert response.headers["cache-control"] == "private, no-store"


@pytest.mark.parametrize(
    ("path", "expected"),
    (
        (
            "/api/v1/public-purchases/access-link/bearer-value",
            "/api/v1/public-purchases/access-link/[REDACTED]",
        ),
        (
            "/api/v1/public-purchases/downloads/signed-ticket",
            "/api/v1/public-purchases/downloads/[REDACTED]",
        ),
        ("/health", "/health"),
    ),
)
def test_access_log_path_redacts_bearers(path: str, expected: str) -> None:
    assert _safe_path(path) == expected
