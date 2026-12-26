# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Google Health HTTP boundary
"""Exercise the registered routes with real account tokens, consent and OAuth state."""

from __future__ import annotations

import os
from collections.abc import Iterator
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from fluctara.db.engine import get_session
from fluctara.db.orm.shared import GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")

_ROOT = "/api/v1/health-data/google-health"
_WEBHOOK = f"{_ROOT}/webhook"
_PREFIX = "FLUCTARA_GOOGLE_HEALTH_"
_OWNERS: set[str] = set()
_CONFIG = {
    "CLIENT_ID": "example.apps.googleusercontent.com",
    "CLIENT_SECRET": "synthetic-client-secret",
    "REDIRECT_URI": "https://example.org/google/callback",
    "WEBHOOK_SECRET": "Bearer synthetic-google-delivery",
    "SUBSCRIPTION": "fluctara-test",
}


@pytest.fixture(scope="module")
def api() -> TestClient:
    """Exercise middleware and lazy route registration together."""
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def settings() -> Iterator[None]:
    """Isolate the operator's environment from temporary test configuration."""
    original = {_PREFIX + key: os.environ.get(_PREFIX + key) for key in _CONFIG}
    original["FLUCTARA_PHI_ENCRYPTION_KEY"] = os.environ.get("FLUCTARA_PHI_ENCRYPTION_KEY")
    try:
        os.environ["FLUCTARA_PHI_ENCRYPTION_KEY"] = uuid4().hex
        os.environ.update({_PREFIX + key: value for key, value in _CONFIG.items()})
        yield
    finally:
        for name, previous in original.items():
            if previous is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = previous
        with get_session() as db:
            db.execute(
                delete(GenericStore).where(
                    GenericStore.engine.in_(("health_data", "health_connectors")),
                    GenericStore.user_id.in_(_OWNERS),
                )
            )
            db.commit()
        _OWNERS.clear()


def _account() -> dict[str, str]:
    owner = uuid4().hex
    _OWNERS.add(owner)
    return {"Authorization": f"Bearer {create_token(owner, _AUTH_SECRET)}"}


def _grant(api: TestClient, headers: dict[str, str]) -> str:
    reply = api.post(
        "/api/v1/health-data/consents",
        headers=headers,
        json={"source": "google_health", "scope": ["steps"]},
    )
    assert reply.status_code == 201
    return str(reply.json()["id"])


def test_google_requires_account_except_exact_webhook(api: TestClient) -> None:
    """Only the signed POST uses provider authentication."""
    for path in ("authorize", "callback", "sync"):
        assert api.post(f"{_ROOT}/{path}").status_code == 401
    assert api.delete(f"{_ROOT}/connection").status_code == 401
    assert api.get(_WEBHOOK).status_code == 401


def test_google_disabled_without_operator_settings(api: TestClient) -> None:
    """Missing credentials give an actionable refusal before provider calls."""
    del os.environ[_PREFIX + "CLIENT_SECRET"]
    del os.environ[_PREFIX + "SUBSCRIPTION"]
    reply = api.post(f"{_ROOT}/sync", headers=_account())
    assert reply.status_code == 501
    assert "CLIENT_SECRET" in reply.json()["detail"]
    challenge = api.post(_WEBHOOK, json={"type": "verification"})
    assert challenge.status_code == 501
    assert "SUBSCRIPTION" in challenge.json()["detail"]


def test_google_consent_and_state_are_account_bound(api: TestClient) -> None:
    """An account cannot authorize another account's grant or complete its browser flow."""
    owner, other = _account(), _account()
    grant = {"consent_id": _grant(api, owner)}
    path = f"{_ROOT}/authorize"
    assert api.post(path, headers=other, json=grant).status_code == 400
    reply = api.post(path, headers=owner, json=grant)
    assert reply.status_code == 200 and reply.headers["cache-control"] == "no-store"
    url = urlsplit(reply.json()["authorization_url"])
    assert (url.scheme, url.netloc) == ("https", "accounts.google.com")
    params = parse_qs(url.query)
    assert params["redirect_uri"] == [_CONFIG["REDIRECT_URI"]]
    assert params["scope"] == [
        "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly"
    ]
    assert params["code_challenge_method"] == ["S256"]
    assert "code_verifier" not in params and _CONFIG["CLIENT_SECRET"] not in reply.text
    state = params["state"][0]
    assert len(state) >= 43
    rejected = api.post(
        f"{_ROOT}/callback", headers=other, json={"state": state, "code": "synthetic-code"}
    )
    assert rejected.status_code == 400
    assert state not in rejected.text and "synthetic-code" not in rejected.text
    # Whitespace fails local OAuth validation before any outbound request.
    malformed = {"state": state, "code": "invalid code"}
    failed = api.post(f"{_ROOT}/callback", headers=owner, json=malformed)
    assert failed.status_code == 502
    assert state not in failed.text and "invalid code" not in failed.text
    assert api.post(f"{_ROOT}/callback", headers=owner, json=malformed).status_code == 400


def test_google_account_rejects_provider_overrides(api: TestClient) -> None:
    """Malformed callback and authorization inputs never echo browser secrets."""
    headers = _account()
    for route, body in (
        ("authorize", {"consent_id": "a", "redirect_uri": "https://example.invalid/"}),
        ("callback", {"code": "private-code"}),
        ("callback", {"state": "private-state", "code": "private-code", "access_token": "private"}),
    ):
        reply = api.post(f"{_ROOT}/{route}", headers=headers, json=body)
        assert reply.status_code == 422
        assert "private" not in reply.text


def test_google_unconnected_account(api: TestClient) -> None:
    """An account without a grant cannot sync and has no connection to remove."""
    headers = _account()
    assert api.post(f"{_ROOT}/sync", headers=headers).status_code == 400
    reply = api.delete(f"{_ROOT}/connection", headers=headers)
    assert reply.status_code == 200
    assert reply.json() == {"disconnected": False}


def test_google_webhook_verification(api: TestClient) -> None:
    """Only the exact authorized challenge bypasses the signature requirement."""
    headers = {"Authorization": _CONFIG["WEBHOOK_SECRET"]}
    challenge = {"type": "verification"}
    assert api.post(_WEBHOOK, json=challenge).status_code == 401
    assert api.post(_WEBHOOK, headers=_account(), json=challenge).status_code == 401
    reply = api.post(_WEBHOOK, headers=headers, json=challenge)
    assert reply.status_code == 200 and not reply.content
    assert api.post(_WEBHOOK, headers=headers, json=[challenge]).status_code == 401
    assert api.post(_WEBHOOK, headers=headers, content=b"{").status_code == 400
    assert api.post(_WEBHOOK, headers=headers, content=b"x" * 1_048_577).status_code == 413


def test_unicode_validation_does_not_return_the_code(api: TestClient) -> None:
    """The outer Unicode boundary precedes OAuth request validation."""
    reply = api.post(
        f"{_ROOT}/callback",
        headers={**_account(), "Content-Type": "application/json"},
        content=rb'{"state":"value","code":"sensitive\ud800"}',
    )
    assert reply.status_code == 422
    assert "sensitive" not in reply.text


def test_signing_key_outage_requests_redelivery() -> None:
    """A key service failure during a signed batch must not acknowledge the delivery."""
    import httpx
    from cryptography.hazmat.primitives.asymmetric import ec

    from fluctara.api.v1.google_health import google_receiver
    from fluctara.health_data.connectors.google_notifications import GoogleHealthWebhook
    from tests.google_health_support import sign_notice

    def local_failure(request: httpx.Request) -> None:
        """Use a real unreachable local port without contacting the Google key service."""
        request.url = httpx.URL("http://127.0.0.1:0/")

    secret = _CONFIG["WEBHOOK_SECRET"]
    key = ec.generate_private_key(ec.SECP256R1())
    headers = {"Authorization": secret, "GOOGLE-HEALTH-API-SIGNATURE": sign_notice(key, b"[]")}
    with httpx.Client(event_hooks={"request": [local_failure]}, trust_env=False) as client:
        receiver = GoogleHealthWebhook(secret, client=client)
        app = create_app()
        app.dependency_overrides[google_receiver] = lambda: receiver
        reply = TestClient(app).post(_WEBHOOK, headers=headers, content=b"[]")
        assert reply.status_code == 503


def test_google_status_requires_encrypted_storage(api: TestClient) -> None:
    """Expose neither a functional connection nor its details with the key removed."""
    headers = _account()
    assert api.get(f"{_ROOT}/connection").status_code == 401
    result = api.get(f"{_ROOT}/connection", headers=headers)
    assert result.status_code == 200 and result.json() is None
    del os.environ["FLUCTARA_PHI_ENCRYPTION_KEY"]
    result = api.get(f"{_ROOT}/connection", headers=headers)
    assert result.status_code == 501
    assert "encrypted storage" in result.json()["detail"]


def test_chunked_webhook_enforces_its_own_limit() -> None:
    """Exercise the mounted intake without a proxy or a global request body limit."""
    from fastapi import FastAPI

    from fluctara.api.v1.google_health import router

    app = FastAPI()
    app.include_router(router)
    chunks = iter((b"[" + b" " * 524287, b" " * 524288, b"]"))
    response = TestClient(app).post(_WEBHOOK, content=chunks)
    assert response.status_code == 413
    assert response.json()["detail"] == "Google Health notification too large"


def test_tracker_keeps_its_field_diagnostics_outside_the_exchange(api: TestClient) -> None:
    """A missing tracker scope still names the field a person needs to supply."""
    result = api.post(
        "/api/v1/health-data/consents", headers=_account(), json={"source": "google_health"}
    )
    assert result.status_code == 422
    assert result.json()["detail"][0]["loc"] == ["body", "scope"]
