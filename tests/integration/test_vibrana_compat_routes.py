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

import fluctara.api.v1.vibrana as vibrana_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_engine() -> None:
    """Reset module-level engine cache so each test starts with a clean state."""
    vibrana_module._engine = None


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


class TestVibranaExisting:
    """Coverage for the pre-existing /api/v1/vibrana routes."""

    def test_modes(self, client: TestClient) -> None:
        r = client.get("/api/v1/vibrana/modes")
        assert r.status_code == 200
        assert "modes" in r.json()
        assert len(r.json()["modes"]) >= 5

    def test_patterns(self, client: TestClient) -> None:
        r = client.get("/api/v1/vibrana/patterns")
        assert r.status_code == 200
        assert "patterns" in r.json()

    def test_configure(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/vibrana/configure",
            json={"mode": "healing", "pattern": "thirteen_fold"},
        )
        assert r.status_code == 200

    def test_session_start(self, client: TestClient) -> None:
        r = client.post("/api/v1/vibrana/session/start")
        assert r.status_code == 200

    def test_session_stop(self, client: TestClient) -> None:
        client.post("/api/v1/vibrana/session/start")
        r = client.post("/api/v1/vibrana/session/stop")
        assert r.status_code == 200

    def test_sync(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/vibrana/sync",
            json={"audio_freq": 10.0, "coherence": 0.5},
        )
        assert r.status_code == 200

    def test_geometry_default(self, client: TestClient) -> None:
        r = client.get("/api/v1/vibrana/geometry")
        assert r.status_code == 200

    def test_geometry_with_pattern(self, client: TestClient) -> None:
        r = client.get("/api/v1/vibrana/geometry?pattern=thirteen_fold")
        assert r.status_code == 200

    def test_state(self, client: TestClient) -> None:
        r = client.get("/api/v1/vibrana/state")
        assert r.status_code == 200

    def test_audio_generation(self, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
        """Audio generation route — Rust audio engine mocked with NumPy stub."""
        from typing import Any

        import numpy as np
        from numpy.typing import NDArray

        from fluctara.sacredgeometry.visualizer import SacredGeometryVisualizer

        def _fake_generate_audio(
            self: SacredGeometryVisualizer, duration_s: float, sample_rate: int
        ) -> tuple[NDArray[Any], NDArray[Any]]:
            n = int(duration_s * sample_rate)
            t = np.linspace(0.0, duration_s, n, endpoint=False, dtype=np.float32)
            return np.sin(2 * np.pi * 440 * t), np.sin(2 * np.pi * 442 * t)

        monkeypatch.setattr(SacredGeometryVisualizer, "generate_audio", _fake_generate_audio)

        r = client.post(
            "/api/v1/vibrana/audio",
            json={"duration_s": 0.5, "sample_rate": 8000, "bit_depth": 16},
        )
        assert r.status_code == 200
        assert r.headers["content-type"] == "audio/wav"
        assert r.content[:4] == b"RIFF"
