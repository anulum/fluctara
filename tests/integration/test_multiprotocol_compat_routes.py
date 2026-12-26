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

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import fluctara.api.v1.multiprotocolentrainmentcompat as entrainment_module
from fluctara.api.v1.privacy import reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")

_BIOFEEDBACK = "/api/v2/phase14/biofeedback"
_STATUS = "/api/v2/phase14/session/status"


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


@pytest.fixture
def biometric_choice(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """The module's caller with ``PUR-BIOMETRIC`` granted in an isolated rights store."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    granted = client.post(
        "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
    )
    assert granted.status_code == 200, granted.text
    yield client
    reset_rights_store()


class TestBiofeedbackChoice:
    """A reading needs ``PUR-BIOMETRIC``; withdrawing it forgets the session's readings."""

    def test_without_the_choice_a_reading_is_refused_and_not_kept(
        self, client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Without the choice the reading is a 403 and the derived score stays at 0."""
        monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
        reset_rights_store()
        try:
            r = client.post(_BIOFEEDBACK, json={"source": "hrv", "value": 7.0})
            assert r.status_code == 403
            assert r.json()["detail"]["code"] == "privacy_choice_required"
            assert client.get(_STATUS).json()["entrainment_score"] == 0.0
        finally:
            reset_rights_store()

    def test_withdrawing_the_choice_forgets_readings_and_keeps_the_session(
        self, biometric_choice: TestClient
    ) -> None:
        """After withdrawal the readings and scores are gone; the running protocol stays."""
        client = biometric_choice
        client.post("/api/v2/phase14/session/start", json={"protocol": "focus_peak"})
        client.post(_BIOFEEDBACK, json={"source": "hrv", "value": 7.0})
        assert client.get(_STATUS).json()["entrainment_score"] > 0
        withdrawn = client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC")
        assert withdrawn.json() == {"withdrawn": True}
        status = client.get(_STATUS).json()
        assert (status["entrainment_score"], status["coherence_score"]) == (0.0, 0.0)
        assert status["active"] is True
        # After a new grant the score comes from the new reading alone (1.0 / 10), not
        # from the mean with the forgotten 7.0 reading ((7.0 + 1.0) / 2 / 10).
        regranted = client.post(
            "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
        )
        assert regranted.status_code == 200
        client.post(_BIOFEEDBACK, json={"source": "eeg", "value": 1.0})
        assert client.get(_STATUS).json()["entrainment_score"] == 0.1

    def test_forgetting_without_readings_drops_nothing(self) -> None:
        """An account with no session or no readings has nothing to forget."""
        assert entrainment_module.forget_session_biofeedback("nobody", Session()) == 0


class TestBiofeedbackSources:
    """Sources are short identifiers, and a session keeps a bounded number of them."""

    @pytest.mark.parametrize("source", ["", "HRV", "two words", "1hrv", "x" * 33, "hrv-1"])
    def test_an_invalid_source_is_422(self, biometric_choice: TestClient, source: str) -> None:
        """Empty, upper-case, spaced, digit-first, too long or dashed sources are refused."""
        r = biometric_choice.post(_BIOFEEDBACK, json={"source": source, "value": 1.0})
        assert r.status_code == 422

    def test_a_session_keeps_at_most_the_maximum_of_sources(
        self, biometric_choice: TestClient
    ) -> None:
        """The cap admits that many sources, refuses one more, and still updates known ones."""
        client = biometric_choice
        cap = entrainment_module.MAX_BIOFEEDBACK_SOURCES
        for i in range(cap):
            assert (
                client.post(_BIOFEEDBACK, json={"source": f"s{i}", "value": 5.0}).status_code == 200
            )
        refused = client.post(_BIOFEEDBACK, json={"source": "one_more", "value": 5.0})
        assert refused.status_code == 422
        assert refused.json()["detail"] == f"A session keeps at most {cap} biofeedback sources"
        assert client.post(_BIOFEEDBACK, json={"source": "s0", "value": 9.0}).status_code == 200
        assert (
            client.post(_BIOFEEDBACK, json={"source": "one_more", "value": 5.0}).status_code == 422
        )


@pytest.mark.usefixtures("biometric_choice")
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

        # Verify every branch of erase_user_data (absent, session-only, sync-only, both).
        assert entrainment_module.erase_user_data("erase_absent") == 0
        entrainment_module._session_for("sess_only")
        assert entrainment_module.erase_user_data("sess_only") == 1
        entrainment_module._sync_for("sync_only")
        assert entrainment_module.erase_user_data("sync_only") == 1
        entrainment_module._sync_for("test_user")
        assert entrainment_module.erase_user_data("test_user") == 2
        assert entrainment_module.erase_user_data("test_user") == 0
