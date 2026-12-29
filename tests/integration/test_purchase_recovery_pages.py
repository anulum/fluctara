# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Guest purchase recovery integration
"""Public HTML recovery uses real purchase custody, mail queue and token exchange."""

from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1.commerce_unavailable import CHECKOUT_UNAVAILABLE
from fluctara.api.v1.purchase_pages import RECOVERY_PATH, SESSION_COOKIE, VAULT_PATH
from fluctara.server import create_app
from tests.integration.test_purchase_access_routes import (
    NOW,
    RouteHarness,
    _mail_token,
    _paid_session,
)
from tests.integration.test_purchase_access_routes import (
    routes as routes,
)
from tests.unit.test_purchase_access import ASSET_ID


@dataclass
class RecoveryHarness:
    app: FastAPI
    client: TestClient
    purchase: RouteHarness


@pytest.fixture
def recovery(routes: RouteHarness) -> Iterator[RecoveryHarness]:
    app = create_app()
    purchase_app = routes.client.app
    assert isinstance(purchase_app, FastAPI)
    app.dependency_overrides.update(purchase_app.dependency_overrides)
    # The actual service/DB/mail fixtures own their lifecycle; app startup is not needed.
    client = TestClient(app, base_url="https://testserver")
    try:
        yield RecoveryHarness(app, client, routes)
    finally:
        client.close()


def test_public_form_and_recovery_are_enumeration_safe(recovery: RecoveryHarness) -> None:
    _paid_session(recovery.purchase)
    page = recovery.client.get(RECOVERY_PATH)
    assert page.status_code == 200
    assert 'autocomplete="email"' in page.text
    before = len(recovery.purchase.mail.list_outbox(status="queued"))
    known = recovery.client.post(RECOVERY_PATH, data={"email": "buyer@example.com"})
    unknown = recovery.client.post(RECOVERY_PATH, data={"email": "unknown@example.com"})
    assert known.status_code == unknown.status_code == 200
    assert known.text == unknown.text
    assert len(recovery.purchase.mail.list_outbox(status="queued")) == before + 1
    for response in [page, known, unknown]:
        assert response.headers["cache-control"] == "private, no-store"
        assert response.headers["referrer-policy"] == "no-referrer"
        assert "buyer@example.com" not in response.text
        assert "unknown@example.com" not in response.text
    # Refreshing the confirmation is a GET and does not rotate or resend a link.
    recovery.client.get(str(known.url))
    assert len(recovery.purchase.mail.list_outbox(status="queued")) == before + 1
    token = _mail_token(recovery.purchase)
    exchanged = recovery.client.get("/api/v1/public-purchases/access-link/" + token)
    assert exchanged.status_code == 200
    assert "Your programme is ready" in exchanged.text
    assert token not in exchanged.text


@pytest.mark.parametrize(
    "body,status",
    [
        ("email=invalid", 400),
        ("email=a%40example.com&email=b%40example.com", 400),
        ("email=a%40example.com&unexpected=true", 400),
        ("email=" + "x" * 4096, 413),
        ("%FF", 400),
    ],
)
def test_invalid_form_does_not_queue_mail(
    recovery: RecoveryHarness, body: str, status: int
) -> None:
    response = recovery.client.post(
        RECOVERY_PATH, content=body, headers={"Content-Type": "application/x-www-form-urlencoded"}
    )
    assert response.status_code == status
    assert 'role="alert"' in response.text
    assert recovery.purchase.mail.list_outbox(status="queued") == []


def test_recovery_rejects_cross_origin_and_wrong_encoding(recovery: RecoveryHarness) -> None:
    response = recovery.client.post(
        RECOVERY_PATH,
        data={"email": "buyer@example.com"},
        headers={"Origin": "https://unrelated.example"},
    )
    assert response.status_code == 403
    assert (
        recovery.client.post(RECOVERY_PATH, json={"email": "buyer@example.com"}).status_code == 415
    )
    assert recovery.purchase.mail.list_outbox(status="queued") == []


def test_recovery_budget_and_expired_vault_keep_a_customer_path(recovery: RecoveryHarness) -> None:
    _paid_session(recovery.purchase)
    from fluctara.commerce.purchase_access import MAX_RECOVERIES_PER_WINDOW

    before = len(recovery.purchase.mail.list_outbox(status="queued"))
    bodies = [
        recovery.client.post(RECOVERY_PATH, data={"email": "buyer@example.com"}).text
        for _ in range(MAX_RECOVERIES_PER_WINDOW + 2)
    ]
    assert len(set(bodies)) == 1
    assert (
        len(recovery.purchase.mail.list_outbox(status="queued"))
        == before + MAX_RECOVERIES_PER_WINDOW
    )
    recovery.client.cookies.clear()
    expired = recovery.client.get("/api/v1/public-purchases/vault")
    assert expired.status_code == 404
    assert RECOVERY_PATH in expired.text


@pytest.mark.parametrize("site,status", [("same-origin", 200), ("cross-site", 403), ("none", 403)])
def test_opaque_origin_requires_same_origin_fetch(
    recovery: RecoveryHarness, site: str, status: int
) -> None:
    response = recovery.client.post(
        RECOVERY_PATH,
        data={"email": "unknown@example.com"},
        headers={"Origin": "null", "Sec-Fetch-Site": site},
    )
    assert response.status_code == status
    assert recovery.purchase.mail.list_outbox(status="queued") == []


def test_recovery_failure_offers_safe_retry(recovery: RecoveryHarness) -> None:
    from fluctara.db.models import CommercePurchaseAccessRecord

    _paid_session(recovery.purchase)
    custody = recovery.purchase.db.query(CommercePurchaseAccessRecord).one()
    custody.email_ciphertext = "unsupported"
    recovery.purchase.db.commit()
    before = len(recovery.purchase.mail.list_outbox(status="queued"))
    response = recovery.client.post(RECOVERY_PATH, data={"email": "buyer@example.com"})
    assert response.status_code == 503
    assert "Please try again later" in response.text
    assert 'role="alert"' in response.text
    assert "buyer@example.com" not in response.text
    assert "unsupported" not in response.text
    assert len(recovery.purchase.mail.list_outbox(status="queued")) == before


def test_checkout_form_failure_has_customer_recovery_path(recovery: RecoveryHarness) -> None:
    from tests.integration.test_purchase_access_routes import _form_data

    form = _form_data()
    form["terms_version"] = "outdated"
    response = recovery.client.post("/api/v1/public-purchases/checkout", data=form)
    assert response.status_code == 409
    assert response.headers["content-type"].startswith("text/html")
    assert 'href="https://fluctara.com/programmes/"' in response.text
    assert RECOVERY_PATH in response.text
    assert 'role="alert"' in response.text
    assert "buyer@example.com" not in response.text
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert recovery.purchase.mail.list_outbox(status="queued") == []


def test_checkout_dependency_error_is_html_but_json_api_stays_json(
    recovery: RecoveryHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fluctara.api.v1 import purchase_access as api
    from fluctara.db.deps import get_db
    from tests.integration.test_purchase_access_routes import _form_data

    monkeypatch.delitem(recovery.app.dependency_overrides, api._fulfilment)
    monkeypatch.setitem(recovery.app.dependency_overrides, get_db, lambda: recovery.purchase.db)
    monkeypatch.setitem(
        recovery.app.dependency_overrides, api.payment_provider, lambda: recovery.purchase.provider
    )
    monkeypatch.setenv("FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON", "invalid-private-config")
    response = recovery.client.post("/api/v1/public-purchases/checkout", data=_form_data())
    assert response.status_code == 503
    assert response.headers["content-type"].startswith("text/html")
    assert "invalid-private-config" not in response.text
    assert "Polar product mapping" not in response.text
    assert RECOVERY_PATH in response.text
    machine = recovery.client.post("/api/v1/public-purchases", json={})
    assert machine.status_code == 503
    assert machine.json()["detail"] == CHECKOUT_UNAVAILABLE
    from fluctara.platform.auth import create_token, get_auth_secret

    missing = recovery.client.get(
        "/api/v1/not-a-route",
        headers={"Authorization": f"Bearer {create_token('account-alice', get_auth_secret())}"},
    )
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Not Found"}


def test_valid_purchase_form_still_redirects(recovery: RecoveryHarness) -> None:
    from tests.integration.test_purchase_access_routes import _form_data

    response = recovery.client.post(
        "/api/v1/public-purchases/checkout", data=_form_data(), follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"] == "https://sandbox.polar.sh/checkout/polar_c_one"


@pytest.mark.parametrize("token", ["short", "x" * 257, "invalid-token-with-@-characters-123456"])
def test_malformed_access_link_is_private_html_with_recovery(
    recovery: RecoveryHarness, token: str
) -> None:
    """Damaged email links do not echo their bearer or strand a buyer in JSON."""
    response = recovery.client.get("/api/v1/public-purchases/access-link/" + token)
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-robots-tag"] == "noindex, nofollow, noarchive"
    assert "This access link is not available" in response.text
    assert RECOVERY_PATH in response.text
    assert token not in response.text
    assert recovery.purchase.mail.list_outbox(status="queued") == []


@pytest.mark.parametrize("suffix", ["", "/"])
def test_missing_access_token_offers_recovery(recovery: RecoveryHarness, suffix: str) -> None:
    response = recovery.client.get("/api/v1/public-purchases/access-link" + suffix)
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")
    assert RECOVERY_PATH in response.text
    assert recovery.purchase.mail.list_outbox(status="queued") == []


@pytest.mark.parametrize("email,expected", [('"not-an-email"', "not-an-email"), ("NaN", "nan")])
def test_machine_validation_remains_json_and_finite_safe(
    recovery: RecoveryHarness, email: str, expected: str
) -> None:
    response = recovery.client.post(
        "/api/v1/public-purchases/recovery",
        content='{"email": ' + email + "}",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/json")
    error = response.json()["detail"][0]
    assert error["loc"] == ["body", "email"]
    assert error["input"] == expected
    assert recovery.purchase.mail.list_outbox(status="queued") == []


@pytest.mark.parametrize("retry_header", ["Retry-After", "retry-after"])
def test_checkout_dependency_throttle_preserves_retry_without_provider_headers(
    recovery: RecoveryHarness, retry_header: str
) -> None:
    from starlette.exceptions import HTTPException

    from fluctara.api.v1 import purchase_access as api
    from tests.integration.test_purchase_access_routes import _form_data

    def unavailable_checkout() -> None:
        raise HTTPException(
            503,
            "private provider failure",
            headers={retry_header: "60", "X-Provider-Debug": "private-provider-data"},
        )

    recovery.app.dependency_overrides[api._fulfilment] = unavailable_checkout
    response = recovery.client.post("/api/v1/public-purchases/checkout", data=_form_data())
    assert response.status_code == 503
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["retry-after"] == "60"
    assert "x-provider-debug" not in response.headers
    assert "private provider failure" not in response.text
    assert "private-provider-data" not in response.text
    assert RECOVERY_PATH in response.text
    assert recovery.purchase.mail.list_outbox(status="queued") == []


def test_the_vault_names_the_first_download_of_each_file(recovery: RecoveryHarness) -> None:
    """A buyer reads the time on which the refund rules of the terms of sale depend."""
    token = _paid_session(recovery.purchase)["session_token"]
    headers = {"Cookie": f"{SESSION_COOKIE}={token}"}

    def shown() -> str:
        """Return the page that lists the purchased files."""
        return recovery.client.get(VAULT_PATH, headers=headers).text

    files = shown().count('<div class="asset">')
    assert files > 1 and shown().count("Not downloaded yet") == files

    started = recovery.client.post(
        f"{VAULT_PATH}/assets/{ASSET_ID}", headers=headers, follow_redirects=False
    )
    address = started.headers["location"].removeprefix("https://api.fluctara.test")
    assert shown().count("Not downloaded yet") == files
    assert recovery.client.get(address).status_code == 200

    page = shown()
    assert page.count("Not downloaded yet") == files - 1
    assert f"First download {NOW:%Y-%m-%d %H:%M} UTC" in page


def test_a_head_request_does_not_spend_the_emailed_link(recovery: RecoveryHarness) -> None:
    """A mail scanner that asks for the headers of the link leaves it to the buyer."""
    _paid_session(recovery.purchase)
    recovery.client.post(RECOVERY_PATH, data={"email": "buyer@example.com"})
    link = "/api/v1/public-purchases/access-link/" + _mail_token(recovery.purchase)
    assert recovery.client.head(link).status_code == 401
    assert SESSION_COOKIE not in recovery.client.cookies
    opened = recovery.client.get(link)
    assert opened.status_code == 200
    assert "Your programme is ready" in opened.text
