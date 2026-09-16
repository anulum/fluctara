# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Feature Availability Alias Tests
"""Integration tests for the short feature-availability alias routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_ALIASES = (
    "/api/v3/phase6a/status",
    "/api/v3/phase6b/status",
    "/api/v3/phase6c/status",
    "/api/v3/phase6d/status",
)


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


class TestServiceStatus:
    def test_status_reports_the_measured_service_health(self, client: TestClient) -> None:
        from fluctara import __version__

        body = client.get("/api/v3/status").json()
        assert body["service"] == "fluctara"
        assert body["version"] == __version__
        assert body["api"] == "ok"
        assert body["status"] in {"ok", "degraded"}
        assert body["uptime_seconds"] >= 0


class TestSurfaceAliases:
    @pytest.mark.parametrize("path", _ALIASES)
    def test_alias_reports_mount_state_of_its_prefixes(self, client: TestClient, path: str) -> None:
        body = client.get(path).json()
        assert body["basis"] == "route_mount"
        assert body["surfaces"]
        for surface in body["surfaces"]:
            assert surface["prefix"].startswith("/api/")
            assert isinstance(surface["mounted"], bool)

    def test_mount_state_is_read_from_the_running_router(self, client: TestClient) -> None:
        body = client.get("/api/v3/phase6a/status").json()
        prefixes = {s["prefix"]: s["mounted"] for s in body["surfaces"]}
        assert prefixes["/api/v2/eeg"] is True

    def test_an_unmounted_prefix_is_reported_as_absent(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import fluctara.api.v1.featurestatuscompat as module

        monkeypatch.setitem(module._SURFACES, "eeg", ("/api/v9/not-served",))
        body = client.get("/api/v3/phase6a/status").json()
        assert body["surfaces"] == [{"prefix": "/api/v9/not-served", "mounted": False}]

    def test_grouped_alias_covers_every_named_group(self, client: TestClient) -> None:
        body = client.get("/api/v3/phases-36-40/status").json()
        assert set(body) == {
            "clinical_protocols",
            "ai_voice",
            "immersive",
            "sleep",
            "clinical_expansion",
        }
        assert body["clinical_protocols"]["surfaces"][0]["mounted"] is True


class TestWearableStatus:
    def test_devices_carry_their_catalogue_status_and_requirement(self, client: TestClient) -> None:
        body = client.get("/api/v3/phase13/status").json()
        assert body["basis"] == "route_mount + device_catalogue"
        devices = {entry["device"]: entry for entry in body["devices"]}
        assert set(devices) == {
            "garmin",
            "whoop_band",
            "apple_watch",
            "focuscalm",
            "apollo_neuro",
        }
        garmin = devices["garmin"]
        assert garmin["integration"] == DEVICE_CATALOG[DeviceType.GARMIN].integration.value
        assert garmin["display_name"] == DEVICE_CATALOG[DeviceType.GARMIN].display_name
        assert garmin["requirement"]

    def test_no_route_claims_a_feature_is_available(self, client: TestClient) -> None:
        # The old aliases answered ``available: true`` for capabilities nothing had built.
        for path in (*_ALIASES, "/api/v3/phase13/status", "/api/v3/phases-36-40/status"):
            assert "available" not in client.get(path).text
