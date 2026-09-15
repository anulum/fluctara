# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — FocusCalm Compat Routes Tests
"""Contract tests for the eight FocusCalm standalone-compat routes.

FocusCalm cannot be reached (no published protocol, no BrainFlow board): scans find
nothing, operations answer 501 with the catalogue requirement, and ids are 404.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_E = "/api/v1/focuscalm"
_REQUIREMENT = DEVICE_CATALOG[DeviceType.FOCUSCALM].paths[0].requirement


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Return a client authenticated as ``test_user``."""
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


class TestFocusCalmCompat:
    """Every route states that no FocusCalm can be reached."""

    def test_scan_finds_nothing_and_says_why(self, client: TestClient) -> None:
        """A scan is empty with the catalogue status and requirement."""
        r = client.post(f"{_E}/scan")
        assert r.status_code == 200
        assert r.json() == {
            "available": False,
            "devices": [],
            "integration": "not_integrated",
            "requirement": _REQUIREMENT,
        }

    @pytest.mark.parametrize(
        ("path", "body"),
        [
            ("/connect", {"device_serial": "FC-SECRET-SERIAL"}),
            ("/calibrate?device_id=fc_x", {"duration_seconds": 30}),
            ("/session/start", {"device_id": "fc_x", "session_type": "calm"}),
        ],
    )
    def test_operations_are_refused(
        self, client: TestClient, path: str, body: dict[str, object]
    ) -> None:
        """Connecting, calibrating and starting a session answer 501."""
        r = client.post(f"{_E}{path}", json=body)
        assert r.status_code == 501
        payload = r.json()
        assert payload["provider"] == "focuscalm"
        assert payload["integration"] == "not_integrated"
        assert payload["requirement"] == _REQUIREMENT
        assert "SECRET" not in r.text

    def test_session_type_is_still_validated(self, client: TestClient) -> None:
        """An invalid session type is 422 before the refusal."""
        r = client.post(f"{_E}/session/start", json={"device_id": "fc_x", "session_type": "x"})
        assert r.status_code == 422

    def test_disconnect(self, client: TestClient) -> None:
        """A named device is 404; disconnecting all removes nothing."""
        assert client.post(f"{_E}/disconnect?device_id=fc_x").status_code == 404
        r = client.post(f"{_E}/disconnect")
        assert r.status_code == 200
        assert r.json() == {"disconnected": True, "removed_count": 0}

    def test_ids_are_not_found(self, client: TestClient) -> None:
        """Session stop, metrics and device lookup are 404."""
        stop = client.post(f"{_E}/session/stop", json={"session_id": "fcs_x"})
        assert stop.status_code == 404
        assert stop.json() == {"detail": "Session not found"}
        metrics = client.get(f"{_E}/metrics", params={"session_id": "fcs_x"})
        assert metrics.status_code == 404
        device = client.get(f"{_E}/device/fc_x")
        assert device.status_code == 404
        assert device.json() == {"detail": "Device not found"}
