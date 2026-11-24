# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multi-Protocol Entrainment Compat Routes Tests
"""Integration tests for the 17 /api/v2/phase14/* standalone-compat routes.

These exercise the multi-protocol entrainment, session lifecycle, cross-modal
sync, biofeedback, intensity, and status routes served by
``fluctara.api.v1.multiprotocolentrainmentcompat``.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.multiprotocolentrainmentcompat as entrainment_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    # Session and sync state are now owner-namespaced (user_id -> state); a
    # fresh caller lazily gets a clean default, so clearing the stores between
    # tests restores the idle baseline the contract assertions expect.
    entrainment_module._sessions.clear()
    entrainment_module._syncs.clear()


class TestProtocolsAndStartup:
    def test_get_protocols(self, client: TestClient) -> None:
        r = client.get("/api/v2/phase14/protocols")
        assert r.status_code == 200
        body = r.json()
        assert "deep_relaxation" in body["protocols"]

    def test_start_session_valid(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/phase14/session/start",
            json={"protocol": "deep_relaxation"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["started"] is True
        assert body["protocol"] == "deep_relaxation"

    def test_start_session_unknown_protocol(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/phase14/session/start",
            json={"protocol": "BOGUS"},
        )
        assert r.status_code == 404
        assert r.json()["detail"] == "Protocol not found"

    def test_start_custom_session(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/phase14/session/start-custom",
            json={
                "name": "My Protocol",
                "phases": [
                    {"name": "ramp", "duration_seconds": 60},
                    {"name": "hold", "duration_seconds": 300},
                ],
                "adaptation_strategy": "fixed",
            },
        )
        assert r.status_code == 200
        assert r.json()["phases_loaded"] == 2

    def test_start_custom_session_empty_phases(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/phase14/session/start-custom",
            json={"name": "Empty", "phases": []},
        )
        assert r.status_code == 400


class TestSessionLifecycle:
    def test_pause_without_active(self, client: TestClient) -> None:
        r = client.post("/api/v2/phase14/session/pause")
        assert r.json()["success"] is False

    def test_resume_without_active(self, client: TestClient) -> None:
        r = client.post("/api/v2/phase14/session/resume")
        assert r.json()["success"] is False

    def test_full_lifecycle(self, client: TestClient) -> None:
        client.post(
            "/api/v2/phase14/session/start",
            json={"protocol": "focus_peak"},
        )
        pause = client.post("/api/v2/phase14/session/pause")
        assert pause.json()["success"] is True
        resume = client.post("/api/v2/phase14/session/resume")
        assert resume.json()["success"] is True
        stop = client.post("/api/v2/phase14/session/stop")
        assert stop.json()["stopped"] is True

    def test_pause_already_paused(self, client: TestClient) -> None:
        client.post("/api/v2/phase14/session/start", json={"protocol": "focus_peak"})
        client.post("/api/v2/phase14/session/pause")
        # Second pause still returns success (already paused)
        r = client.post("/api/v2/phase14/session/pause")
        assert r.status_code == 200

    def test_resume_without_pause(self, client: TestClient) -> None:
        client.post("/api/v2/phase14/session/start", json={"protocol": "focus_peak"})
        r = client.post("/api/v2/phase14/session/resume")
        assert r.json()["success"] is False

    def test_session_status_idle(self, client: TestClient) -> None:
        r = client.get("/api/v2/phase14/session/status")
        assert r.json()["active"] is False

    def test_session_status_active(self, client: TestClient) -> None:
        client.post("/api/v2/phase14/session/start", json={"protocol": "focus_peak"})
        r = client.get("/api/v2/phase14/session/status")
        assert r.json()["active"] is True

    def test_modalities(self, client: TestClient) -> None:
        r = client.get("/api/v2/phase14/session/modalities")
        assert len(r.json()["modalities"]) >= 5


class TestBiofeedback:
    def test_biofeedback_update(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/phase14/biofeedback",
            json={"source": "hrv", "value": 7.5},
        )
        assert r.json()["success"] is True

    def test_biofeedback_updates_scores(self, client: TestClient) -> None:
        client.post(
            "/api/v2/phase14/biofeedback",
            json={"source": "hrv", "value": 7.0},
        )
        r = client.get("/api/v2/phase14/session/status")
        body = r.json()
        assert body["entrainment_score"] > 0

        # JSON booleans are rejected rather than coerced to 1.0.
        bool_resp = client.post(
            "/api/v2/phase14/biofeedback",
            json={"source": "hrv", "value": True},
        )
        assert bool_resp.status_code == 422

        # Negative and large finite readings never overflow float64 and stay in [0.0, 1.0].
        neg = client.post("/api/v2/phase14/biofeedback", json={"source": "hrv", "value": -50.0})
        assert neg.status_code == 200
        assert client.get("/api/v2/phase14/session/status").json()["entrainment_score"] == 0.0

        lo_a = client.post("/api/v2/phase14/biofeedback", json={"source": "hrv", "value": -1e308})
        lo_b = client.post("/api/v2/phase14/biofeedback", json={"source": "eeg", "value": -1e308})
        assert lo_a.status_code == 200
        assert lo_b.status_code == 200
        assert client.get("/api/v2/phase14/session/status").json()["entrainment_score"] == 0.0

        hi_a = client.post("/api/v2/phase14/biofeedback", json={"source": "hrv", "value": 1e308})
        hi_b = client.post("/api/v2/phase14/biofeedback", json={"source": "eeg", "value": 1e308})
        assert hi_a.status_code == 200
        assert hi_b.status_code == 200
        assert client.get("/api/v2/phase14/session/status").json()["entrainment_score"] == 1.0


class TestSync:
    def test_sync_status(self, client: TestClient) -> None:
        r = client.get("/api/v2/phase14/sync/status")
        body = r.json()
        assert body["mode"] == "free_running"
        assert body["master_frequency_hz"] == 10.0

    def test_set_sync_mode(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/phase14/sync/mode",
            json={"mode": "phase_locked"},
        )
        assert r.status_code == 200
        assert r.json()["mode"] == "phase_locked"

    def test_set_sync_mode_invalid(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/phase14/sync/mode",
            json={"mode": "BOGUS"},
        )
        assert r.status_code == 400
        assert r.json()["detail"] == "Invalid sync mode"

    def test_set_master_frequency(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/phase14/sync/frequency",
            json={"frequency": 40.0},
        )
        assert r.json()["frequency"] == 40.0

    def test_set_frequency_out_of_range(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/phase14/sync/frequency",
            json={"frequency": 999.0},
        )
        assert r.status_code == 422
        assert (
            client.post("/api/v2/phase14/sync/frequency", json={"frequency": True}).status_code
            == 422
        )

    def test_phase_alignment(self, client: TestClient) -> None:
        r = client.get("/api/v2/phase14/sync/alignment")
        body = r.json()
        assert "audio_binaural" in body["alignment"]

    def test_patterns(self, client: TestClient) -> None:
        r = client.get("/api/v2/phase14/sync/patterns")
        assert len(r.json()["patterns"]) >= 4

    def test_harmonics_default(self, client: TestClient) -> None:
        r = client.get("/api/v2/phase14/sync/harmonics")
        body = r.json()
        assert body["base_frequency"] == 10.0
        assert len(body["harmonics"]) == 7
        assert 7.83 in body["schumann"]

    def test_harmonics_custom_base(self, client: TestClient) -> None:
        r = client.get("/api/v2/phase14/sync/harmonics?base_freq=20.0")
        assert r.json()["base_frequency"] == 20.0
        for bad in ("0", "-5", "20001", "nan", "inf", "1e308"):
            assert client.get(f"/api/v2/phase14/sync/harmonics?base_freq={bad}").status_code == 422


class TestIntensityAndStatus:
    def test_set_intensity(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/phase14/intensity",
            json={"intensity": 0.75},
        )
        assert r.json()["intensity"] == 0.75

    def test_intensity_out_of_range(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/phase14/intensity",
            json={"intensity": 1.5},
        )
        assert r.status_code == 422
        assert client.post("/api/v2/phase14/intensity", json={"intensity": True}).status_code == 422

    def test_status_idle(self, client: TestClient) -> None:
        r = client.get("/api/v2/phase14/status")
        body = r.json()
        assert body["components"]["entrainment_coordinator"]["state"] == "idle"

    def test_status_running(self, client: TestClient) -> None:
        client.post("/api/v2/phase14/session/start", json={"protocol": "focus_peak"})
        r = client.get("/api/v2/phase14/status")
        assert r.json()["components"]["entrainment_coordinator"]["state"] == "running"

    def test_status_paused(self, client: TestClient) -> None:
        client.post("/api/v2/phase14/session/start", json={"protocol": "focus_peak"})
        client.post("/api/v2/phase14/session/pause")
        r = client.get("/api/v2/phase14/status")
        assert r.json()["components"]["entrainment_coordinator"]["state"] == "paused"
