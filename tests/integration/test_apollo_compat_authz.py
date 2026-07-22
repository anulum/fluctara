# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Apollo Neuro Compat Session/Device Ownership Authorisation Tests
"""Two-real-token authorisation tests for /api/v1/apollo/*.

The Apollo vibrotactile compat surface binds a device and a session to the
caller who created them, but four routes acted on a device / session by id with
no caller identity: `disconnect` (deleting any device by id, and with no id
wiping EVERY user's devices), `vibe/stop`, `intensity`, and `session/{id}` (each
reading or mutating any session by id — the session summary carries the owner's
id, vibe, intensity and timing). This is the R20/R22 no-identity shape plus a
global-wipe DoS.

These tests drive an owner and a separate attacker (two distinct bearer tokens)
and assert cross-user session reads/mutations are refused (404, identical to a
missing id), the owner's session and device survive the attacker's attempts, the
no-id disconnect removes only the caller's own devices, and the owner's own
access still works.
"""

from __future__ import annotations

from typing import cast

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.apollocompat as apollo_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _as(user_id: str) -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    apollo_module._devices.clear()
    apollo_module._sessions.clear()


@pytest.fixture
def owner() -> TestClient:
    return _as("owner_alice")


@pytest.fixture
def attacker() -> TestClient:
    return _as("attacker_bob")


# -----------------------------------------------------------------------------
# The stateless scan / catalogue / recommendation routes require identity
# -----------------------------------------------------------------------------


class TestUnauthenticatedReferenceRoutes:
    """The device scan, the vibe catalogue and the recommendation route answered
    any caller. Each now takes `Depends(get_current_user_id)`; an anonymous call
    with an otherwise-valid query is refused 401."""

    @pytest.fixture
    def anon(self) -> TestClient:
        # Explicitly token-less — the `_as()`/owner/attacker clients carry a token.
        return TestClient(create_app())

    def test_scan_requires_identity(self, anon: TestClient) -> None:
        assert anon.post("/api/v1/apollo/scan").status_code == 401

    def test_vibes_requires_identity(self, anon: TestClient) -> None:
        assert anon.get("/api/v1/apollo/vibes").status_code == 401

    def test_recommend_requires_identity(self, anon: TestClient) -> None:
        r = anon.get(
            "/api/v1/apollo/recommend",
            params={"state": "stressed", "time_of_day": "morning"},
        )
        assert r.status_code == 401


def _connect(client: TestClient) -> str:
    return cast("str", client.post("/api/v1/apollo/connect", json={}).json()["device_id"])


def _start(client: TestClient, intensity: float = 0.6) -> str:
    value: str = client.post(
        "/api/v1/apollo/vibe/start",
        json={"vibe": "energy", "intensity": intensity, "duration_minutes": 10},
    ).json()["session_id"]
    return value


# -----------------------------------------------------------------------------
# Sessions — the attacker cannot read or mutate another user's session
# -----------------------------------------------------------------------------


class TestSessionOwnership:
    def test_attacker_cannot_read_session(self, owner: TestClient, attacker: TestClient) -> None:
        sid = _start(owner)
        r = attacker.get(f"/api/v1/apollo/session/{sid}")
        assert r.status_code == 404
        assert "owner_alice" not in r.text

    def test_non_owned_session_is_indistinguishable_from_missing(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid = _start(owner)
        foreign = attacker.get(f"/api/v1/apollo/session/{sid}")
        missing = attacker.get("/api/v1/apollo/session/avs_missing")
        assert foreign.status_code == missing.status_code == 404

    def test_attacker_cannot_stop_owner_session(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid = _start(owner)
        assert (
            attacker.post("/api/v1/apollo/vibe/stop", json={"session_id": sid}).status_code == 404
        )
        # The owner's session is still running (never stopped).
        assert owner.get(f"/api/v1/apollo/session/{sid}").json()["stopped_at"] is None

    def test_attacker_cannot_adjust_owner_intensity(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        sid = _start(owner, intensity=0.6)
        r = attacker.post("/api/v1/apollo/intensity", json={"session_id": sid, "intensity": 0.1})
        assert r.status_code == 404
        # The owner's intensity is untouched.
        assert owner.get(f"/api/v1/apollo/session/{sid}").json()["intensity"] == 0.6


# -----------------------------------------------------------------------------
# Devices — disconnect is confined to the caller's own devices
# -----------------------------------------------------------------------------


class TestDeviceOwnership:
    def test_attacker_cannot_disconnect_owner_device_by_id(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        did = _connect(owner)
        assert attacker.post(f"/api/v1/apollo/disconnect?device_id={did}").status_code == 404
        # The owner can still disconnect their own device → it survived.
        assert owner.post(f"/api/v1/apollo/disconnect?device_id={did}").status_code == 200

    def test_blanket_disconnect_removes_only_callers_devices(
        self, owner: TestClient, attacker: TestClient
    ) -> None:
        owner_device = _connect(owner)
        _connect(attacker)
        # The attacker's no-id disconnect wipes only their own device(s).
        removed = attacker.post("/api/v1/apollo/disconnect").json()["removed_count"]
        assert removed == 1
        # The owner's device survived and is still theirs to disconnect.
        assert owner.post(f"/api/v1/apollo/disconnect?device_id={owner_device}").status_code == 200


# -----------------------------------------------------------------------------
# Owner access is unaffected by the ownership gate
# -----------------------------------------------------------------------------


class TestOwnerAccessUnaffected:
    def test_owner_full_lifecycle(self, owner: TestClient) -> None:
        _connect(owner)
        sid = _start(owner)
        assert owner.get(f"/api/v1/apollo/session/{sid}").status_code == 200
        assert (
            owner.post(
                "/api/v1/apollo/intensity", json={"session_id": sid, "intensity": 0.4}
            ).status_code
            == 200
        )
        assert (
            owner.post("/api/v1/apollo/vibe/stop", json={"session_id": sid}).json()["status"]
            == "stopped"
        )
