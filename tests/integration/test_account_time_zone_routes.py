# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test account time-zone routes
"""The account time zone is set through ``/auth/preferences`` and used by ARSIS.

A real account in a fresh in-memory user store logs in, stores an IANA zone, and the ARSIS
recommendation route reports and uses that zone. Names that are not IANA zones are refused.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.platform.user_store_provider as provider
from fluctara.mail.provider import reset_mail_provider
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.platform.store import UserStore
from fluctara.platform.user_store_provider import get_user_store, reset_user_store
from fluctara.server import create_app


@pytest.fixture
def account() -> Iterator[tuple[TestClient, dict[str, str]]]:
    """A client and the bearer headers of a logged-in account in a fresh user store."""
    provider.reset_user_store()
    reset_mail_provider(close_store=True)
    provider._store = UserStore(":memory:")
    provider.get_user_store().create_user("tz@example.test", "Tz", "secret123")
    client = TestClient(create_app())
    login = client.post(
        "/api/v1/auth/login", json={"email": "tz@example.test", "password": "secret123"}
    )
    assert login.status_code == 200, login.text
    try:
        yield client, {"Authorization": f"Bearer {login.json()['token']}"}
    finally:
        provider.reset_user_store()


def _recommend(client: TestClient, headers: dict[str, str]) -> dict[str, Any]:
    """Ask ARSIS for recommendations without context."""
    response = client.post("/api/v1/arsis/recommendations", json={}, headers=headers)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def test_arsis_uses_the_zone_the_account_stored(
    account: tuple[TestClient, dict[str, str]],
) -> None:
    """Before a zone is set ARSIS reports UTC; afterwards the account's zone and its offset."""
    client, headers = account
    assert _recommend(client, headers)["time_zone"] == "UTC"
    saved = client.patch(
        "/api/v1/auth/preferences",
        json={"preferences": {"time_zone": "America/Los_Angeles"}},
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["preferences"]["time_zone"] == "America/Los_Angeles"
    body = _recommend(client, headers)
    assert body["time_zone"] == "America/Los_Angeles"
    assert body["local_time"][-6:] in {"-07:00", "-08:00"}
    me = client.get("/api/v1/auth/me", headers=headers).json()
    assert me["preferences"]["time_zone"] == "America/Los_Angeles"


@pytest.mark.parametrize("bad", ["Mars/Olympus", "../../etc/passwd", "", 42])
def test_a_name_that_is_not_an_iana_zone_is_refused(
    account: tuple[TestClient, dict[str, str]], bad: object
) -> None:
    """A non-IANA ``time_zone`` is a 422 and changes nothing; other preferences still save."""
    client, headers = account
    refused = client.patch(
        "/api/v1/auth/preferences", json={"preferences": {"time_zone": bad}}, headers=headers
    )
    assert refused.status_code == 422
    preferences = client.get("/api/v1/auth/me", headers=headers).json()["preferences"] or {}
    assert "time_zone" not in preferences
    other = client.patch(
        "/api/v1/auth/preferences", json={"preferences": {"theme": "dark"}}, headers=headers
    )
    assert other.status_code == 200


def test_preferences_merge_preserves_unrelated_keys_and_default_only_cannot_override_explicit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Automatic default-only and manual zone writes preserve unrelated keys and explicit choice."""
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    reset_user_store()
    try:
        app = create_app()
        client_tokyo = TestClient(app, base_url="https://localhost")
        client_zurich = TestClient(app, base_url="https://localhost")
        user = get_user_store().create_user("race-tz@example.test", "Race", "password-12345")
        # Seed existing unrelated preferences before first-use zone write.
        get_user_store().update_preferences(
            user.id,
            {"theme": "light", "reduce_motion": True},
        )
        token = create_token(user.id, get_auth_secret(), token_type="access")
        headers = {"Authorization": f"Bearer {token}"}

        # Client B (Zurich) initializes first, then explicitly selects America/Los_Angeles.
        init_b = client_zurich.patch(
            "/api/v1/auth/preferences",
            json={"preferences": {"time_zone": "Europe/Zurich"}, "set_if_missing": True},
            headers=headers,
        )
        assert init_b.status_code == 200
        assert init_b.json()["preferences"] == {
            "theme": "light",
            "reduce_motion": True,
            "time_zone": "Europe/Zurich",
        }

        explicit_b = client_zurich.patch(
            "/api/v1/auth/preferences",
            json={"preferences": {"time_zone": "America/Los_Angeles"}},
            headers=headers,
        )
        assert explicit_b.status_code == 200
        assert explicit_b.json()["preferences"] == {
            "theme": "light",
            "reduce_motion": True,
            "time_zone": "America/Los_Angeles",
        }

        # Delayed Client A (Tokyo) first-use default-only request arrives AFTER explicit save.
        delayed_a = client_tokyo.patch(
            "/api/v1/auth/preferences",
            json={"preferences": {"time_zone": "Asia/Tokyo"}, "set_if_missing": True},
            headers=headers,
        )
        assert delayed_a.status_code == 200
        assert delayed_a.json()["preferences"] == {
            "theme": "light",
            "reduce_motion": True,
            "time_zone": "America/Los_Angeles",
        }

        # GET /api/v1/auth/me and ARSIS both confirm America/Los_Angeles and preserved keys.
        me = client_tokyo.get("/api/v1/auth/me", headers=headers)
        assert me.status_code == 200
        assert me.json()["preferences"] == {
            "theme": "light",
            "reduce_motion": True,
            "time_zone": "America/Los_Angeles",
        }
        rec = client_tokyo.post("/api/v1/arsis/recommendations", json={}, headers=headers)
        assert rec.status_code == 200
        assert rec.json()["time_zone"] == "America/Los_Angeles"
    finally:
        reset_user_store()
