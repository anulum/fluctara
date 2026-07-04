# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — FocusCalm Device/Session Cross-User Authorisation Tests
"""Two-token authorisation tests for /api/v1/focuscalm/* devices and sessions.

`connect` stamps the calling account onto the device it mints and
`session/start` onto the session. Before the ownership fix the device/session
routes resolved a record by its id alone behind the global ``AuthMiddleware``:
any authenticated account could read another's device (its owner id + serial),
read or stop another's session, calibrate against and flip the ``calibrated``
flag on another's device, and start a session on it. Worse, ``disconnect`` with
no ``device_id`` cleared the **entire** device store across every account — a
fleet-wide denial of service. These tests pin the boundary: a foreign device or
session id is indistinguishable from a missing one (404, no existence oracle),
the no-argument ``disconnect`` removes only the caller's own devices, and a
foreign device's ``calibrated`` flag and a foreign session's state are never
touched by another account.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.focuscalmcompat as focuscalm_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_E = "/api/v1/focuscalm"


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state() -> None:
    focuscalm_module._devices.clear()
    focuscalm_module._sessions.clear()
    focuscalm_module._calibrations.clear()


def _auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


def _connect(client: TestClient, uid: str) -> str:
    r = client.post(f"{_E}/connect", json={}, headers=_auth(uid))
    assert r.status_code == 200
    device_id: str = r.json()["device_id"]
    return device_id


def _start(client: TestClient, uid: str, device_id: str) -> str:
    r = client.post(
        f"{_E}/session/start",
        json={"device_id": device_id, "session_type": "focus"},
        headers=_auth(uid),
    )
    assert r.status_code == 200
    session_id: str = r.json()["session_id"]
    return session_id


class TestDeviceReadConfinement:
    def test_foreign_device_is_404(self, app_client: TestClient) -> None:
        dev = _connect(app_client, "alice")
        r = app_client.get(f"{_E}/device/{dev}", headers=_auth("bob"))
        assert r.status_code == 404

    def test_owner_reads_own_device(self, app_client: TestClient) -> None:
        dev = _connect(app_client, "alice")
        r = app_client.get(f"{_E}/device/{dev}", headers=_auth("alice"))
        assert r.status_code == 200
        assert r.json()["device_id"] == dev
        assert r.json()["user_id"] == "alice"

    def test_foreign_indistinguishable_from_missing(self, app_client: TestClient) -> None:
        dev = _connect(app_client, "alice")
        foreign = app_client.get(f"{_E}/device/{dev}", headers=_auth("bob"))
        missing = app_client.get(f"{_E}/device/fc_does_not_exist", headers=_auth("bob"))
        assert foreign.status_code == missing.status_code == 404
        assert foreign.json() == missing.json()


class TestSessionReadConfinement:
    def test_foreign_metrics_is_404(self, app_client: TestClient) -> None:
        dev = _connect(app_client, "alice")
        sess = _start(app_client, "alice", dev)
        r = app_client.get(f"{_E}/metrics?session_id={sess}", headers=_auth("bob"))
        assert r.status_code == 404

    def test_owner_reads_own_metrics(self, app_client: TestClient) -> None:
        dev = _connect(app_client, "alice")
        sess = _start(app_client, "alice", dev)
        r = app_client.get(f"{_E}/metrics?session_id={sess}", headers=_auth("alice"))
        assert r.status_code == 200
        assert "focus_score" in r.json() and "calm_score" in r.json()

    def test_foreign_metrics_indistinguishable_from_missing(self, app_client: TestClient) -> None:
        dev = _connect(app_client, "alice")
        sess = _start(app_client, "alice", dev)
        foreign = app_client.get(f"{_E}/metrics?session_id={sess}", headers=_auth("bob"))
        missing = app_client.get(f"{_E}/metrics?session_id=fcs_missing", headers=_auth("bob"))
        assert foreign.status_code == missing.status_code == 404
        assert foreign.json() == missing.json()


class TestSessionStopConfinement:
    def test_foreign_stop_refused_and_no_effect(self, app_client: TestClient) -> None:
        dev = _connect(app_client, "alice")
        sess = _start(app_client, "alice", dev)
        r = app_client.post(f"{_E}/session/stop", json={"session_id": sess}, headers=_auth("bob"))
        assert r.status_code == 404
        # alice's session is untouched — still running (no stopped_at)
        metrics = app_client.get(f"{_E}/metrics?session_id={sess}", headers=_auth("alice"))
        assert metrics.status_code == 200
        alive = app_client.get(f"{_E}/device/{dev}", headers=_auth("alice"))
        assert alive.status_code == 200

    def test_owner_stops_own_session(self, app_client: TestClient) -> None:
        dev = _connect(app_client, "alice")
        sess = _start(app_client, "alice", dev)
        r = app_client.post(f"{_E}/session/stop", json={"session_id": sess}, headers=_auth("alice"))
        assert r.status_code == 200
        assert r.json()["stopped_at"] is not None


class TestCalibrateConfinement:
    def test_foreign_calibrate_refused_flag_untouched(self, app_client: TestClient) -> None:
        dev = _connect(app_client, "alice")
        r = app_client.post(
            f"{_E}/calibrate?device_id={dev}",
            json={"duration_seconds": 30},
            headers=_auth("bob"),
        )
        assert r.status_code == 404
        # alice's device calibrated flag must remain False (never flipped by bob)
        owner_view = app_client.get(f"{_E}/device/{dev}", headers=_auth("alice"))
        assert owner_view.json()["calibrated"] is False

    def test_owner_calibrates_own_device(self, app_client: TestClient) -> None:
        dev = _connect(app_client, "alice")
        r = app_client.post(
            f"{_E}/calibrate?device_id={dev}",
            json={"duration_seconds": 30},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        owner_view = app_client.get(f"{_E}/device/{dev}", headers=_auth("alice"))
        assert owner_view.json()["calibrated"] is True


class TestSessionStartConfinement:
    def test_start_on_foreign_device_is_404(self, app_client: TestClient) -> None:
        dev = _connect(app_client, "alice")
        r = app_client.post(
            f"{_E}/session/start",
            json={"device_id": dev, "session_type": "focus"},
            headers=_auth("bob"),
        )
        assert r.status_code == 404

    def test_owner_starts_on_own_device(self, app_client: TestClient) -> None:
        dev = _connect(app_client, "alice")
        r = app_client.post(
            f"{_E}/session/start",
            json={"device_id": dev, "session_type": "focus"},
            headers=_auth("alice"),
        )
        assert r.status_code == 200


class TestDisconnectConfinement:
    def test_foreign_targeted_disconnect_refused(self, app_client: TestClient) -> None:
        dev = _connect(app_client, "alice")
        r = app_client.post(f"{_E}/disconnect?device_id={dev}", headers=_auth("bob"))
        assert r.status_code == 404
        # alice's device survives
        assert app_client.get(f"{_E}/device/{dev}", headers=_auth("alice")).status_code == 200

    def test_no_arg_disconnect_scoped_to_caller(self, app_client: TestClient) -> None:
        # alice owns two devices, bob owns one
        dev_a1 = _connect(app_client, "alice")
        dev_a2 = _connect(app_client, "alice")
        dev_b = _connect(app_client, "bob")
        # bob's fleet-wide clear must remove ONLY his own device
        r = app_client.post(f"{_E}/disconnect", headers=_auth("bob"))
        assert r.status_code == 200
        assert r.json()["removed_count"] == 1
        # alice's two devices are untouched
        assert app_client.get(f"{_E}/device/{dev_a1}", headers=_auth("alice")).status_code == 200
        assert app_client.get(f"{_E}/device/{dev_a2}", headers=_auth("alice")).status_code == 200
        # bob's device is gone
        assert app_client.get(f"{_E}/device/{dev_b}", headers=_auth("bob")).status_code == 404

    def test_owner_targeted_disconnect(self, app_client: TestClient) -> None:
        dev = _connect(app_client, "alice")
        r = app_client.post(f"{_E}/disconnect?device_id={dev}", headers=_auth("alice"))
        assert r.status_code == 200
        assert r.json()["device_id"] == dev


class TestUnauthenticated:
    def test_routes_require_a_token(self, app_client: TestClient) -> None:
        assert app_client.post(f"{_E}/connect", json={}).status_code == 401
        assert app_client.post(f"{_E}/disconnect").status_code == 401
        assert app_client.post(f"{_E}/calibrate", json={"duration_seconds": 30}).status_code == 401
        assert (
            app_client.post(
                f"{_E}/session/start",
                json={"device_id": "x", "session_type": "focus"},
            ).status_code
            == 401
        )
        assert app_client.post(f"{_E}/session/stop", json={"session_id": "x"}).status_code == 401
        assert app_client.get(f"{_E}/metrics?session_id=x").status_code == 401
        assert app_client.get(f"{_E}/device/x").status_code == 401
