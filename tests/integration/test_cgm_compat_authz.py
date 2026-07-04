# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGM Compat Cross-User Authorisation Tests
"""Two-token authorisation tests for /api/v2/cgm/*.

Continuous glucose monitoring is per-patient: the connection state, the
alert thresholds and the glucose reading stream all belong to one account.
Before the per-account fix these lived in a single process-global ``_state``
dict plus a shared ``_readings`` list behind the global ``AuthMiddleware``:
any authenticated account observed and mutated another's session — reading
another's connection/device via ``GET /status``, flipping another's
connection off via ``/disconnect``, clobbering another's thresholds via
``PUT /settings``, and acknowledging another's alerts. These tests pin the
boundary — each account drives its own CGM session.

The reading stream is synthesised on demand (no real-device mirror is wired
into this module, verified at source), so today's confidentiality exposure
is the session state rather than PHI; the per-account keying also confines
any real glucose data should a mirror be added later.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.cgmcompat as cgm_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_E = "/api/v2/cgm"


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state() -> None:
    cgm_module._sessions.clear()


def _auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


class TestConnectionConfinement:
    def test_foreign_status_does_not_see_another_users_connection(
        self, app_client: TestClient
    ) -> None:
        app_client.post(f"{_E}/connect/simulated", headers=_auth("alice"))
        bob = app_client.get(f"{_E}/status", headers=_auth("bob")).json()
        # Bob connected nothing: his own session is disconnected with no readings.
        assert bob["connected"] is False
        assert bob["device_type"] is None
        assert bob["reading_count"] == 0

    def test_owner_sees_own_connection(self, app_client: TestClient) -> None:
        app_client.post(f"{_E}/connect/simulated", headers=_auth("alice"))
        alice = app_client.get(f"{_E}/status", headers=_auth("alice")).json()
        assert alice["connected"] is True
        assert alice["device_type"] == "simulated"
        assert alice["reading_count"] > 0

    def test_foreign_disconnect_does_not_disconnect_another_user(
        self, app_client: TestClient
    ) -> None:
        app_client.post(f"{_E}/connect/simulated", headers=_auth("alice"))
        app_client.post(f"{_E}/disconnect", headers=_auth("bob"))
        alice = app_client.get(f"{_E}/status", headers=_auth("alice")).json()
        assert alice["connected"] is True


class TestSettingsConfinement:
    def test_foreign_settings_update_does_not_change_another_users_thresholds(
        self, app_client: TestClient
    ) -> None:
        app_client.put(
            f"{_E}/settings",
            json={"low_threshold_mg_dl": 55, "high_threshold_mg_dl": 200, "alert_volume": 0.2},
            headers=_auth("alice"),
        )
        app_client.put(
            f"{_E}/settings",
            json={"low_threshold_mg_dl": 90, "high_threshold_mg_dl": 150, "alert_volume": 0.9},
            headers=_auth("bob"),
        )
        assert cgm_module._sessions["alice"]["settings"]["low_threshold_mg_dl"] == 55
        assert cgm_module._sessions["bob"]["settings"]["low_threshold_mg_dl"] == 90


class TestReadingsConfinement:
    def test_accounts_keep_independent_reading_streams(self, app_client: TestClient) -> None:
        app_client.post(f"{_E}/connect/simulated", headers=_auth("alice"))
        app_client.get(f"{_E}/readings", headers=_auth("bob"))  # bob seeds his own stream
        alice_readings = cgm_module._sessions["alice"]["readings"]
        bob_readings = cgm_module._sessions["bob"]["readings"]
        assert alice_readings is not bob_readings
        # Truncating alice's stream leaves bob's intact.
        alice_readings.clear()
        assert len(bob_readings) > 0


class TestAlertConfinement:
    def test_foreign_acknowledge_does_not_touch_another_users_alert(
        self, app_client: TestClient
    ) -> None:
        alice_session = cgm_module._session_for("alice")
        alice_session["alerts"].append({"id": "a1", "severity": "warning", "acknowledged": False})
        # Bob acknowledges index 0 — against his own (empty) alert list, not alice's.
        r = app_client.post(f"{_E}/alerts/0/acknowledge", headers=_auth("bob")).json()
        assert r["acknowledged"] is False
        assert r["reason"] == "out_of_range"
        assert alice_session["alerts"][0]["acknowledged"] is False


class TestUnauthenticated:
    def test_status_requires_authentication(self, app_client: TestClient) -> None:
        assert app_client.get(f"{_E}/status").status_code == 401

    def test_connect_requires_authentication(self, app_client: TestClient) -> None:
        assert app_client.post(f"{_E}/connect/simulated").status_code == 401

    def test_settings_requires_authentication(self, app_client: TestClient) -> None:
        assert app_client.put(f"{_E}/settings", json={}).status_code == 401
