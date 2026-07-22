# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wearables Compat Ownership Authorisation Tests
"""Two-real-token authorisation tests for the wearable bridge routes.

The per-user surfaces (Apple device registry, Garmin/Whoop, Huawei) already key
their state by the bearer-token subject. Four surfaces did not, and each is
exercised here with an owner and a separate attacker (two distinct bearer
tokens):

* Apple Watch ``session/{id}/stop`` and ``session/{id}/state`` acted on any
  session by id with no caller identity — the session summary carries the
  owner's id and its heart-rate / HRV metrics.
* Terra ``/data/*`` returned any connection's sleep / daily / activity / body /
  nutrition series by its (enumerable) Terra user id, ``/users`` enumerated every
  account's connections, and ``DELETE /users/{id}`` disconnected any of them —
  none checked that the caller owns the connection (its ``reference_id``).
* Dexcom and EmotiBit held a single module-global connection / device, so any
  authenticated caller read the connector's masked CGM account and glucose, or
  another caller's live EmotiBit biometric stream, and could disconnect them.

The tests assert cross-user reads / mutations are refused (indistinguishably
from missing), the owner's records survive an attacker's attempts, and the
owner's own access is unaffected.
"""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

import fluctara.devices.wearables_compat as wearables_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _as(user_id: str) -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_service() -> None:
    # The compat service is a process-global singleton; start each test clean.
    wearables_module._service = None


@pytest.fixture
def owner() -> TestClient:
    return _as("owner_alice")


@pytest.fixture
def attacker() -> TestClient:
    return _as("intruder_bob")


# -----------------------------------------------------------------------------
# Status routes require identity — they leaked tenant-wide counts to anonymous callers
# -----------------------------------------------------------------------------


class TestStatusRoutesRequireIdentity:
    """The four service ``/status`` routes returned process-global aggregates
    (registered devices, active sessions, connected accounts, ``api_configured``)
    to any caller. Each now takes ``Depends(get_current_user_id)``; a request with
    no bearer token is refused before it can read that state."""

    STATUS_ROUTES = (
        "/api/v2/apple-watch/status",
        "/api/v2/wearables/status",
        "/api/v2/terra/status",
        "/api/v2/huawei/status",
    )

    @pytest.fixture
    def anon(self) -> TestClient:
        # An explicitly token-less client — the shared ``client`` fixture injects a
        # bearer token, so it would never exercise the missing-identity path.
        return TestClient(create_app())

    @pytest.mark.parametrize("route", STATUS_ROUTES)
    def test_anonymous_status_is_401(self, anon: TestClient, route: str) -> None:
        r = anon.get(route)
        assert r.status_code == 401

    @pytest.mark.parametrize("route", STATUS_ROUTES)
    def test_authenticated_status_is_200(self, owner: TestClient, route: str) -> None:
        # The gate does not disturb an authenticated caller's own read.
        assert owner.get(route).status_code == 200


# -----------------------------------------------------------------------------
# OAuth callbacks must not echo the raw access / refresh tokens
# -----------------------------------------------------------------------------


class TestOAuthCallbackNoCredentialLeak:
    """Completing a wearable / Huawei OAuth callback stored the tokens server-side
    but also returned `access_token`, `refresh_token` and `expires_at` in the
    response body. The tokens are the server's to hold and use on the caller's
    behalf; the callback now returns only the connection outcome and non-secret
    session metadata (scopes, expiry)."""

    def test_wearable_callback_does_not_leak_tokens(self, owner: TestClient) -> None:
        auth_url = owner.get(
            "/api/v2/wearables/auth-url",
            params={"provider": "garmin", "redirect_uri": "https://example.com/cb"},
        ).json()["auth_url"]
        state = parse_qs(urlparse(auth_url).query)["state"][0]
        r = owner.post(
            "/api/v2/wearables/auth/callback",
            json={
                "provider": "garmin",
                "code": "abc12345",
                "redirect_uri": "https://example.com/cb",
                "state": state,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "authenticated"
        assert "credentials" not in body
        assert "access_token" not in r.text
        assert "refresh_token" not in r.text
        # Non-secret session metadata is still surfaced.
        assert "scopes" in body

    def test_huawei_callback_does_not_leak_tokens(self, owner: TestClient) -> None:
        r = owner.post(
            "/api/v2/huawei/auth/callback",
            json={"code": "hwcode12", "redirect_uri": "https://example.com/cb", "state": "s1"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "authenticated"
        assert "credentials" not in body
        assert "access_token" not in r.text
        assert "refresh_token" not in r.text
        assert "scopes" in body


# -----------------------------------------------------------------------------
# Apple Watch sessions are confined to the user who started them
# -----------------------------------------------------------------------------


def _start_watch_session(client: TestClient) -> str:
    client.post("/api/v2/apple-watch/register", json={"device_id": "aw1", "name": "AW"})
    value: str = client.post(
        "/api/v2/apple-watch/session/start",
        json={"device_id": "aw1", "workout_type": "meditation"},
    ).json()["session_id"]
    return value


class TestAppleSessionOwnership:
    def test_attacker_cannot_read_session_state(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid = _start_watch_session(owner)
        r = attacker.get(f"/api/v2/apple-watch/session/{sid}/state")
        assert r.status_code == 404
        assert "owner_alice" not in r.text

    def test_non_owned_session_is_indistinguishable_from_missing(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid = _start_watch_session(owner)
        foreign = attacker.get(f"/api/v2/apple-watch/session/{sid}/state")
        missing = attacker.get("/api/v2/apple-watch/session/watch_absent/state")
        assert foreign.status_code == missing.status_code == 404

    def test_attacker_cannot_stop_owner_session(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid = _start_watch_session(owner)
        assert attacker.post(f"/api/v2/apple-watch/session/{sid}/stop").status_code == 404
        # The owner's session is still streaming (never stopped).
        assert owner.get(f"/api/v2/apple-watch/session/{sid}/state").json()["stopped_at"] is None

    def test_owner_reads_and_stops_own_session(self, owner: TestClient) -> None:
        sid = _start_watch_session(owner)
        assert owner.get(f"/api/v2/apple-watch/session/{sid}/state").status_code == 200
        assert owner.post(f"/api/v2/apple-watch/session/{sid}/stop").json()["state"] == "stopped"


# -----------------------------------------------------------------------------
# Terra connections are confined to their owning Fluctara account (reference_id)
# -----------------------------------------------------------------------------


def _connect_terra(client: TestClient) -> str:
    value: str = client.post("/api/v2/terra/connect/simulated", json={"provider": "OURA"}).json()[
        "user"
    ]["user_id"]
    return value


class TestTerraConnectionOwnership:
    def test_attacker_cannot_enumerate_foreign_connections(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        _connect_terra(owner)
        assert attacker.get("/api/v2/terra/users").json()["count"] == 0
        assert owner.get("/api/v2/terra/users").json()["count"] == 1

    def test_attacker_cannot_read_foreign_biometrics(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        terra_id = _connect_terra(owner)
        for path in ("sleep", "daily", "activity", "body", "nutrition"):
            r = attacker.get(
                f"/api/v2/terra/data/{path}",
                params={"user_id": terra_id, "start_date": "2026-04-09"},
            )
            assert r.status_code == 400
            assert "weight_kg" not in r.text
        comprehensive = attacker.get(
            "/api/v2/terra/data/comprehensive",
            params={"user_id": terra_id, "start_date": "2026-04-09"},
        )
        assert comprehensive.status_code == 400

    def test_foreign_terra_id_indistinguishable_from_unknown(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        terra_id = _connect_terra(owner)
        foreign = attacker.get(
            "/api/v2/terra/data/sleep",
            params={"user_id": terra_id, "start_date": "2026-04-09"},
        )
        unknown = attacker.get(
            "/api/v2/terra/data/sleep",
            params={"user_id": "sim_absent", "start_date": "2026-04-09"},
        )
        assert foreign.status_code == unknown.status_code == 400

    def test_attacker_cannot_disconnect_foreign_connection(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        terra_id = _connect_terra(owner)
        assert attacker.delete(f"/api/v2/terra/users/{terra_id}").status_code == 404
        # A wholly unknown id is refused identically — no existence oracle.
        assert attacker.delete("/api/v2/terra/users/sim_absent").status_code == 404
        # The owner's connection survived and still serves data to the owner.
        assert (
            owner.get(
                "/api/v2/terra/data/sleep",
                params={"user_id": terra_id, "start_date": "2026-04-09"},
            ).status_code
            == 200
        )

    def test_owner_reads_and_disconnects_own_connection(self, owner: TestClient) -> None:
        terra_id = _connect_terra(owner)
        assert (
            owner.get(
                "/api/v2/terra/data/comprehensive",
                params={"user_id": terra_id, "start_date": "2026-04-09", "end_date": "2026-04-10"},
            ).status_code
            == 200
        )
        assert owner.delete(f"/api/v2/terra/users/{terra_id}").json()["status"] == "disconnected"


# -----------------------------------------------------------------------------
# Dexcom connections are per-user, not a shared module-global singleton
# -----------------------------------------------------------------------------


def _connect_dexcom(client: TestClient, username: str) -> None:
    client.post(
        "/api/v2/dexcom/connect",
        json={"username": username, "password": "x", "region": "us"},
    )


class TestDexcomConnectionIsolation:
    def test_attacker_sees_no_foreign_connection(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        _connect_dexcom(owner, "alice_private@clinic.example")
        status = attacker.get("/api/v2/dexcom/status").json()
        assert status["connected"] is False
        assert status["username"] is None
        # Every read / control route is confined to the caller's own connection.
        assert attacker.get("/api/v2/dexcom/current").status_code == 400
        assert attacker.get("/api/v2/dexcom/readings", params={"hours": 6}).status_code == 400
        assert attacker.post("/api/v2/dexcom/polling/start").status_code == 400
        assert attacker.post("/api/v2/dexcom/polling/stop").status_code == 400

    def test_attacker_disconnect_does_not_destroy_owner_connection(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        _connect_dexcom(owner, "alice_private@clinic.example")
        # The attacker's disconnect pops only their own (absent) connection.
        assert attacker.post("/api/v2/dexcom/disconnect").status_code == 200
        assert owner.get("/api/v2/dexcom/current").status_code == 200

    def test_owner_full_dexcom_lifecycle(self, owner: TestClient) -> None:
        _connect_dexcom(owner, "alice_private@clinic.example")
        assert owner.get("/api/v2/dexcom/status").json()["username"] == "al***@clinic.example"
        assert "value_mg_dl" in owner.get("/api/v2/dexcom/current").json()
        assert owner.get("/api/v2/dexcom/readings", params={"hours": 6}).json()["count"] > 0
        assert (
            owner.post("/api/v2/dexcom/polling/start", params={"interval": 300}).json()["status"]
            == "polling"
        )
        assert owner.post("/api/v2/dexcom/polling/stop").json()["status"] == "stopped"
        assert owner.post("/api/v2/dexcom/disconnect").json()["status"] == "disconnected"


# -----------------------------------------------------------------------------
# EmotiBit devices are per-user, not a shared module-global singleton
# -----------------------------------------------------------------------------


class TestEmotiBitDeviceIsolation:
    def test_attacker_cannot_read_or_stop_owner_stream(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        owner.post("/api/v2/emotibit/connect/simulated")
        owner.post("/api/v2/emotibit/stream/start")
        assert attacker.get("/api/v2/emotibit/status").json()["status"] == "disconnected"
        # No read or control route reaches another user's device.
        for path in ("heart-rate", "snapshot", "snapshots", "ppg", "eda", "stress"):
            assert attacker.get(f"/api/v2/emotibit/{path}").status_code == 400
        assert attacker.post("/api/v2/emotibit/stream/start").status_code == 400
        assert attacker.post("/api/v2/emotibit/stream/stop").status_code == 400
        # The owner's stream is untouched.
        assert owner.get("/api/v2/emotibit/status").json()["streaming"] is True

    def test_attacker_disconnect_is_a_noop_without_a_device(self, attacker: TestClient) -> None:
        assert attacker.post("/api/v2/emotibit/disconnect").json()["status"] == "disconnected"

    def test_owner_full_emotibit_lifecycle(self, owner: TestClient) -> None:
        assert owner.post("/api/v2/emotibit/connect/simulated").json()["simulated"] is True
        assert owner.get("/api/v2/emotibit/discover").json()["count"] >= 1
        assert owner.post("/api/v2/emotibit/stream/start").json()["status"] == "streaming"
        assert "heart_rate" in owner.get("/api/v2/emotibit/snapshot").json()
        assert owner.get("/api/v2/emotibit/snapshots").json()["count"] >= 1
        assert owner.get("/api/v2/emotibit/ppg").json()["count"] >= 1
        assert owner.get("/api/v2/emotibit/eda").json()["count"] >= 1
        assert owner.get("/api/v2/emotibit/heart-rate").json()["count"] >= 1
        assert owner.get("/api/v2/emotibit/stress").json()["count"] >= 1
        assert owner.post("/api/v2/emotibit/stream/stop").json()["status"] == "stopped"
        assert owner.post("/api/v2/emotibit/disconnect").json()["status"] == "disconnected"
