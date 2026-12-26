# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WHOOP HTTP boundary
"""Exercise the registered routes with real account tokens, consent and OAuth state."""

from __future__ import annotations

import base64
import hmac
import json
import os
from collections.abc import Iterator
from time import time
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

_ROOT = "/api/v1/health-data/whoop"
_WEBHOOK = f"{_ROOT}/webhook"
_PREFIX = "FLUCTARA_WHOOP_"
_OWNERS: set[str] = set()
_CONFIG = {
    "CLIENT_ID": "example-client",
    "CLIENT_SECRET": "synthetic-client-secret",
    "REDIRECT_URI": "https://example.org/whoop/callback",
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
    """Create a short-lived test account and register it for cleanup."""
    owner = uuid4().hex
    _OWNERS.add(owner)
    return {"Authorization": f"Bearer {create_token(owner, _AUTH_SECRET)}"}


def _grant(api: TestClient, headers: dict[str, str]) -> str:
    """Grant the account read access to WHOOP sleep duration."""
    reply = api.post(
        "/api/v1/health-data/consents",
        headers=headers,
        json={"source": "whoop", "scope": ["sleep_duration"]},
    )
    assert reply.status_code == 201
    return str(reply.json()["id"])


def test_whoop_requires_account_except_exact_webhook(api: TestClient) -> None:
    """Only the notification POST accepts provider authentication."""
    for path in ("authorize", "callback", "sync"):
        assert api.post(f"{_ROOT}/{path}").status_code == 401
    assert api.delete(f"{_ROOT}/connection").status_code == 401
    assert api.get(_WEBHOOK, headers=_account()).status_code == 405
    assert api.get(f"{_ROOT}/connection").status_code == 401


def test_whoop_disabled_without_operator_settings(api: TestClient) -> None:
    """Missing credentials give an actionable refusal before provider calls."""
    del os.environ[_PREFIX + "CLIENT_SECRET"]

    reply = api.post(f"{_ROOT}/sync", headers=_account())
    assert reply.status_code == 501
    assert "CLIENT_SECRET" in reply.json()["detail"]
    notice = api.post(_WEBHOOK, content=b"{}")
    assert notice.status_code == 501
    assert "CLIENT_SECRET" in notice.json()["detail"]


def test_whoop_consent_and_state_are_account_bound(api: TestClient) -> None:
    """An account cannot authorize another account's grant or complete its browser flow."""
    owner, other = _account(), _account()
    grant = {"consent_id": _grant(api, owner)}
    path = f"{_ROOT}/authorize"
    assert api.post(path, headers=other, json=grant).status_code == 400
    reply = api.post(path, headers=owner, json=grant)
    assert reply.status_code == 200 and reply.headers["cache-control"] == "no-store"
    url = urlsplit(reply.json()["authorization_url"])
    assert (url.scheme, url.netloc) == ("https", "api.prod.whoop.com")
    params = parse_qs(url.query)
    assert params["redirect_uri"] == [_CONFIG["REDIRECT_URI"]]
    assert params["scope"] == ["offline read:profile read:sleep"]
    assert url.path == "/oauth/oauth2/auth"
    assert "code_verifier" not in params and _CONFIG["CLIENT_SECRET"] not in reply.text
    state = params["state"][0]
    assert len(state) == 8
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


def test_whoop_account_rejects_provider_overrides(api: TestClient) -> None:
    """Malformed callback and authorization inputs never echo browser secrets."""
    headers = _account()
    for route, body in (
        ("authorize", {"consent_id": "a", "redirect_uri": "https://example.invalid/"}),
        ("callback", {"code": "private-code"}),
        ("callback", {"state": "private-state", "code": "private-code"}),
        ("callback", {"state": "12345678", "code": "private-code", "access_token": "private"}),
    ):
        reply = api.post(f"{_ROOT}/{route}", headers=headers, json=body)
        assert reply.status_code == 422
        assert "private" not in reply.text


def test_whoop_unconnected_account(api: TestClient) -> None:
    """An account without a grant cannot sync and has no connection to remove."""
    headers = _account()
    assert api.post(f"{_ROOT}/sync", headers=headers).status_code == 400
    reply = api.delete(f"{_ROOT}/connection", headers=headers)
    assert reply.status_code == 200
    assert reply.json() == {"disconnected": False}


def test_signed_webhook(api: TestClient) -> None:
    """Acknowledge authenticated notices without disclosing account binding."""
    body = json.dumps(
        {
            "user_id": 456,
            "type": "recovery.updated",
            "id": str(uuid4()),
            "trace_id": str(uuid4()),
        }
    ).encode()
    stamp = str(int(time() * 1000))
    digest = hmac.digest(_CONFIG["CLIENT_SECRET"].encode(), stamp.encode() + body, "sha256")
    headers = {
        "X-WHOOP-Signature-Timestamp": stamp,
        "X-WHOOP-Signature": base64.b64encode(digest).decode(),
    }
    reply = api.post(_WEBHOOK, headers=headers, content=body)
    assert reply.status_code == 200 and reply.content == b""
    assert reply.headers["cache-control"] == "no-store"
    assert api.post(_WEBHOOK, headers=headers, content=body + b" ").status_code == 401
    assert api.post(_WEBHOOK, headers=_account(), content=body).status_code == 401


def test_notification_limits_and_storage(api: TestClient) -> None:
    """Enforce body limits and refuse unsealed storage for both routes."""
    assert api.post(_WEBHOOK, content=b"x" * 16385).status_code == 413
    del os.environ["FLUCTARA_PHI_ENCRYPTION_KEY"]
    assert api.post(_WEBHOOK, content=b"x").status_code == 501
    assert api.get(_ROOT + "/connection", headers=_account()).status_code == 501


def test_missing_redirect_prevents_binding(api: TestClient) -> None:
    """Reject an insecure operator callback without sending a code or secret."""
    owner = _account()
    os.environ[_PREFIX + "REDIRECT_URI"] = "http://example.invalid/"
    response = api.post(
        _ROOT + "/authorize", headers=owner, json={"consent_id": _grant(api, owner)}
    )
    assert response.status_code == 502
    assert _CONFIG["CLIENT_SECRET"] not in response.text
