# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Devices Compat Routes Tests
"""Contract tests for the /api/v1/devices and /api/v3/devices standalone-compat routes.

No hardware bridge stands behind them: scans find nothing, operations answer 501, lists
are empty, ids are 404, and the catalogue-derived and library routes report real state.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import closing
from importlib.metadata import distributions
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.devicescompat as devices_module
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceCategory
from fluctara.platform.auth import create_token, get_auth_secret
from tests.device_driver_installation import Driver, check_installation

_BRIDGE = {"integration": "not_integrated", "requirement": devices_module.BRIDGE_REQUIREMENT}


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    """Open a client authenticated as ``test_user`` for these routes."""
    from fluctara.server import _AUTH_SECRET, create_app

    with closing(TestClient(create_app())) as client:
        client.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
        yield client


def _assert_refused(response: Any) -> None:
    """Assert a 501 hardware-bridge refusal."""
    assert response.status_code == 501, response.text
    body = response.json()
    assert body["provider"] == "hardware_bridge"
    assert body["integration"] == "not_integrated"
    assert body["requirement"]


class TestDevicesV1:
    """The /api/v1/devices compat routes store and scan nothing."""

    def test_scan_finds_nothing(self, client: TestClient) -> None:
        """A scan is empty with the bridge requirement."""
        r = client.post("/api/v1/devices/scan")
        assert r.status_code == 200
        assert r.json() == {"found": []} | _BRIDGE

    def test_connect_by_id_is_refused(self, client: TestClient) -> None:
        """Connecting any id answers 501 and creates nothing."""
        _assert_refused(client.post("/api/v1/devices/dev_anything/connect"))
        assert client.get("/api/v1/devices").json() == {"devices": []}

    @pytest.mark.parametrize(
        ("method", "suffix"),
        [
            ("post", "disconnect"),
            ("get", "health"),
            ("get", "data"),
            ("post", "stream/start"),
            ("post", "stream/stop"),
        ],
    )
    def test_device_ids_are_not_found(self, client: TestClient, method: str, suffix: str) -> None:
        """Every per-device route is 404."""
        r = client.request(method.upper(), f"/api/v1/devices/dev_x/{suffix}")
        assert r.status_code == 404
        assert r.json() == {"detail": "Device not found"}

    def test_aggregates_are_empty(self, client: TestClient) -> None:
        """Dashboard, health and aggregated data report no devices and no values."""
        assert client.get("/api/v1/devices/dashboard").json() == {
            "total": 0,
            "connected": 0,
            "categories": {"eeg": 0, "ble": 0, "wearable": 0},
        }
        assert client.get("/api/v1/devices/health").json() == {"devices": []}
        assert client.get("/api/v1/devices/data/aggregated").json() == {
            "device_count": 0,
            "aggregated": {"heart_rate_mean": None, "hrv_mean": None},
        }


class TestDevicesV3:
    """The /api/v3/devices compat routes report the catalogue and refuse the rest."""

    def test_available_names_only_server_connectable_eeg(self, client: TestClient) -> None:
        """Available EEG names are the catalogue's server-connectable EEG devices."""
        r = client.get("/api/v3/devices/available")
        assert r.status_code == 200
        expected = [
            info.display_name
            for info in DEVICE_CATALOG.values()
            if info.category is DeviceCategory.EEG and info.server_connectable
        ]
        assert r.json() == {
            "categories": {"eeg": expected, "ble": []},
            "connect_through": "/api/v1/devices",
        }
        assert "Mendi fNIRS" not in expected
        assert "FocusCalm" not in expected

    def test_eeg_supported_matches_the_catalogue(self, client: TestClient) -> None:
        """Every EEG entry carries integration; channels only where an adapter reads them."""
        devices = {
            d["device_type"]: d
            for d in client.get("/api/v3/devices/eeg/supported").json()["devices"]
        }
        eeg = {t.value: i for t, i in DEVICE_CATALOG.items() if i.category is DeviceCategory.EEG}
        assert set(devices) == set(eeg)
        cyton = devices["openbci_cyton"]
        assert cyton["server_connectable"] is True
        assert cyton["channels"] == len(eeg["openbci_cyton"].eeg_channels)
        assert cyton["sample_rate"] == eeg["openbci_cyton"].sample_rate
        focuscalm = devices["focuscalm"]
        assert focuscalm == {
            "name": "FocusCalm",
            "device_type": "focuscalm",
            "channels": None,
            "sample_rate": None,
            "integration": "not_integrated",
            "server_connectable": False,
        }

    def test_ble_scan_finds_nothing(self, client: TestClient) -> None:
        """A Bluetooth scan is empty with the bridge requirement."""
        assert client.get("/api/v3/devices/ble/scan").json() == {"devices": []} | _BRIDGE

    @pytest.mark.parametrize(
        ("method", "path", "body"),
        [
            ("post", "/api/v3/devices/eeg/connect", {"device_name": "Muse 2", "port": "/dev/x"}),
            ("post", "/api/v3/devices/ble/connect", {"address": "12:34:56:78:9A:BC"}),
            ("get", "/api/v3/devices/data/current", None),
            ("get", "/api/v3/devices/data/eeg", None),
            ("get", "/api/v3/devices/data/hrv", None),
            ("get", "/api/v3/devices/data/heart-rate", None),
            ("post", "/api/v3/devices/calibrate", {"duration_seconds": 30}),
            ("get", "/api/v3/devices/serial-ports", None),
        ],
    )
    def test_operations_are_refused(
        self, client: TestClient, method: str, path: str, body: dict[str, str] | None
    ) -> None:
        """Connections, sample reads, calibration and port listing answer 501."""
        r = client.request(method.upper(), path, json=body)
        _assert_refused(r)
        assert "12:34:56" not in r.text
        assert "/dev/x" not in r.text

    def test_disconnects_remove_nothing(self, client: TestClient) -> None:
        """Typed and full disconnects report zero devices."""
        for kind in ("eeg", "ble"):
            r = client.post(f"/api/v3/devices/{kind}/disconnect", json={"device_id": "dev_x"})
            assert r.json() == {"disconnected": True, "count": 0}
        assert client.post("/api/v3/devices/disconnect-all").json() == {
            "disconnected_all": True,
            "count": 0,
        }

    @pytest.mark.parametrize("action", ["start", "stop"])
    def test_stream_control(self, client: TestClient, action: str) -> None:
        """A named device is 404; without one nothing streams."""
        named = client.post(f"/api/v3/devices/stream/{action}", json={"device_id": "dev_x"})
        assert named.status_code == 404
        r = client.post(f"/api/v3/devices/stream/{action}", json={})
        assert r.json() == {"streaming": False, "count": 0}

    def test_status_reports_no_bridge(self, client: TestClient) -> None:
        """Status is unavailable with zero devices."""
        assert (
            client.get("/api/v3/devices/status").json()
            == {
                "service": "Hardware Bridge",
                "phase": 16,
                "available": False,
                "devices_total": 0,
                "devices_connected": 0,
                "devices_streaming": 0,
            }
            | _BRIDGE
        )

    def test_libraries_status_reports_installed_packages(self, client: TestClient) -> None:
        """The full application reports the versions in the installed distributions."""
        response = client.get("/api/v3/devices/libraries/status")
        assert response.status_code == 200
        assert response.json() == {"libraries": _installed_libraries()}


def _installed_libraries() -> dict[str, dict[str, bool | str | None]]:
    """Read the package records in the parent before isolating either driver."""
    libraries = {}
    for name in ("brainflow", "bleak"):
        package = next(iter(distributions(name=name)), None)
        libraries[name] = {
            "installed": package is not None,
            "version": package.metadata["Version"] if package is not None else None,
        }
    return libraries


@pytest.mark.parametrize("absent", ["bleak", "brainflow"])
def test_missing_library_leaves_the_other_version_intact(tmp_path: Path, absent: Driver) -> None:
    """Remove one distribution from the child and compare the other with the parent."""
    from fluctara.db.engine import sqlite_url_for_path

    expected = _installed_libraries()
    expected[absent] = {"installed": False, "version": None}
    output = check_installation(
        tmp_path,
        "absent",
        __file__,
        driver=absent,
        timeout=300,
        FLUCTARA_AUTH_DB_PATH=str(tmp_path / "auth.db"),
        FLUCTARA_DB_URL=sqlite_url_for_path(tmp_path / "service.db"),
    )
    assert json.loads(output) == {"libraries": expected}


if __name__ == "__main__":
    from fastapi import FastAPI

    from fluctara.middleware.auth import AuthMiddleware

    app = FastAPI()
    app.add_middleware(AuthMiddleware, secret=get_auth_secret())
    app.include_router(devices_module.router_v3)
    with TestClient(app) as isolated:
        url = "/api/v3/devices/libraries/status"
        assert isolated.get(url).status_code == 401
        token = create_token("library-reader", get_auth_secret())
        result = isolated.get(url, headers={"Authorization": f"Bearer {token}"})
        assert result.status_code == 200
        print(result.text)
