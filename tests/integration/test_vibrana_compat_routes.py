# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Vibrana Compat Routes Tests
"""Integration tests for the 5 vibrana standalone-compat routes (Batch B)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


class TestVibranaCompat:
    def test_status(self, client: TestClient) -> None:
        r = client.get("/api/v1/vibrana/status")
        assert r.status_code == 200
        body = r.json()
        assert body["service"] == "VIBRANA Sacred Geometry Engine"
        assert "available_modes" in body
        assert len(body["available_modes"]) >= 5

    def test_petals_activate(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/vibrana/petals/activate",
            json={"petals": [0, 4, 8, 12], "intensity": 0.8},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["activated_petals"] == [0, 4, 8, 12]
        assert body["count"] == 4
        assert body["intensity"] == 0.8

    def test_petals_activate_filters_invalid(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/vibrana/petals/activate",
            json={"petals": [-1, 0, 13, 100, 5], "intensity": 1.0},
        )
        assert r.status_code == 200
        # Engine filters indices outside [0,12]
        assert r.json()["activated_petals"] == [0, 5]

    def test_geometry_calculate(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/vibrana/geometry/calculate",
            json={"pattern": "thirteen_fold", "scale": 2.0, "time_offset": 0.5},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["scale"] == 2.0
        assert body["time_offset"] == 0.5

    def test_geometry_calculate_invalid(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/vibrana/geometry/calculate",
            json={"pattern": "BOGUS", "scale": 1.0},
        )
        assert r.status_code == 400

    def test_constants(self, client: TestClient) -> None:
        r = client.get("/api/v1/vibrana/constants")
        assert r.status_code == 200
        body = r.json()
        assert abs(body["phi"] - 1.6180339887498949) < 1e-10
        assert body["schumann_resonance_hz"] == 7.83
        assert body["solfeggio_528_hz"] == 528.0
        assert body["om_frequency_hz"] == 136.1

    def test_colors_known_mode(self, client: TestClient) -> None:
        r = client.get("/api/v1/vibrana/colors/healing")
        assert r.status_code == 200
        body = r.json()
        assert body["mode"] == "healing"
        assert "colors" in body
        assert "frequency" in body

    def test_colors_unknown_mode(self, client: TestClient) -> None:
        r = client.get("/api/v1/vibrana/colors/BOGUS")
        assert r.status_code == 400
