# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Predictor, Gamma, EEG, and Effectiveness Compatibility Tests
"""Exercise the predictor, gamma, EEG and effectiveness compatibility routes."""

from __future__ import annotations

import sys
import threading
from collections.abc import Callable, Iterator
from types import FrameType, TracebackType
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from fluctara.api.v1 import eeg_compat, effectiveness_compat, gamma_compat
from fluctara.api.v1.genus import GENUS_PROTOCOL
from tests.effectiveness_accounts import isolated_scores


class _HoldTrackingRLock:
    def __init__(self) -> None:
        self._raw = threading.RLock()
        self._depth = 0
        self._owner: int | None = None
        self.hold_count = 0

    def __enter__(self) -> bool:
        self._raw.acquire()
        if self._depth == 0:
            self.hold_count += 1
            self._owner = threading.get_ident()
        self._depth += 1
        return True

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self._depth -= 1
        if self._depth == 0:
            self._owner = None
        self._raw.release()

    def assert_held(self) -> None:
        """Check that the reading thread owns the lock."""
        assert self._depth > 0 and self._owner == threading.get_ident()


def test_eeg_session_flow(client: TestClient) -> None:
    """The simulated 10 Hz signal has the same spectrum with either backend."""
    from importlib.util import find_spec

    devices = client.get("/api/v2/eeg/devices")
    assert devices.status_code == 200
    assert any(item["device_type"] == "simulated" for item in devices.json()["devices"])

    connect = client.post("/api/v2/eeg/connect", json={"device_type": "simulated"})
    assert connect.status_code == 200

    start = client.post("/api/v2/eeg/session/start", json={"target_frequency": 10.0})
    assert start.status_code == 200
    session_id = start.json()["session_id"]
    assert session_id

    state = client.get("/api/v2/eeg/session/state")
    assert state.status_code == 200
    assert state.json()["recording"] is True
    snapshot = state.json()["state"]
    service = eeg_compat._get_eeg_service("test_user")
    if find_spec("fluctara_engine") is None:
        assert service._engine is None
    else:
        assert service._engine is not None

    assert snapshot["simulated"] is True
    assert snapshot["peak_frequency_hz"] == 10.0
    assert snapshot["dominant_band"] == "alpha"
    # The two 10 Hz tones add in phase. The 20 Hz harmonic falls in beta.
    # For 256 samples the symmetric Hann window has mean square 3/8 * 255/256.
    # A sine contributes half its squared amplitude, half in positive frequencies.
    scale = (3 / 8) * (255 / 256) / 4
    alpha = 1.35**2 * scale
    beta = 0.15**2 * scale
    assert snapshot["band_powers"]["alpha"] == pytest.approx(alpha, abs=0.0001)
    assert snapshot["band_powers"]["beta"] == pytest.approx(beta, abs=0.0001)
    assert snapshot["entrainment_ratio"] == pytest.approx(alpha / (alpha + beta), abs=0.001)

    stop = client.post("/api/v2/eeg/session/stop")
    assert stop.status_code == 200
    assert stop.json()["session_id"] == session_id
    assert stop.json()["average_entrainment"] >= 0


def test_gamma_lifecycle_and_safety(client: TestClient) -> None:
    """Check safety and follow a gamma session from start through pause to history."""
    presets = client.get("/api/v2/gamma/presets")
    assert presets.status_code == 200
    preset_ids = {item["id"] for item in presets.json()["presets"]}
    assert "genus_40hz" in preset_ids

    safety = client.post(
        "/api/v2/gamma/safety-check",
        json={"preset_id": "genus_40hz", "user_conditions": ["epilepsy"]},
    )
    assert safety.status_code == 200
    assert safety.json()["safe"] is False

    start = client.post("/api/v2/gamma/session/start", json={"preset_id": "genus_40hz"})
    assert start.status_code == 200
    session_id = start.json()["session_id"]
    assert session_id

    state = client.get("/api/v2/gamma/session/state")
    assert state.status_code == 200
    assert state.json()["active_session"] is True

    audio = client.get("/api/v2/gamma/session/audio-params")
    assert audio.status_code == 200
    assert audio.json()["active"] is True
    assert audio.json()["params"]["beat_frequency_hz"] == 40.0

    pause = client.post("/api/v2/gamma/session/pause")
    assert pause.status_code == 200
    assert pause.json()["status"] == "paused"

    resume = client.post("/api/v2/gamma/session/resume")
    assert resume.status_code == 200
    assert resume.json()["status"] == "active"

    stop = client.post("/api/v2/gamma/session/stop")
    assert stop.status_code == 200
    assert stop.json()["success"] is True

    history = client.get("/api/v2/gamma/history")
    assert history.status_code == 200
    assert history.json()["sessions"]


@pytest.fixture
def empty_score_history() -> Iterator[None]:
    """Isolate the authenticated caller's baseline and scores between flows."""
    with isolated_scores("test_user"):
        yield


@pytest.mark.usefixtures("empty_score_history")
def test_effectiveness_baseline_and_stats_flow(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Score from the signed-in account's baseline and check its session statistics."""
    metrics = client.get("/api/v2/effectiveness/metrics")
    assert metrics.status_code == 200
    assert metrics.json()["metrics"]

    path = "/api/v2/effectiveness/baseline"
    payload = {
        "user_id": "eff_user",
        "heart_rate_avg": 70.0,
        "hrv_rmssd": 40.0,
        "hrv_sdnn": 50.0,
        "stress_index": 55.0,
        "coherence_ratio": 0.3,
        "alpha_power": 12.0,
        "theta_power": 8.0,
    }
    grant_biometrics("eff_user")
    denied = client.post(path, json=payload)
    assert denied.status_code == 403
    assert denied.json()["detail"]["reason"] == "missing_grant"
    assert client.get(path + "/eff_user").json()["has_baseline"] is False

    grant_biometrics("test_user")
    baseline = client.post(path, json=payload)
    assert baseline.status_code == 200
    assert baseline.json()["success"] is True

    baseline_get = client.get("/api/v2/effectiveness/baseline/eff_user")
    assert baseline_get.status_code == 200
    assert baseline_get.json()["has_baseline"] is True
    assert baseline_get.json()["user_id"] == "test_user"

    score = client.post(
        "/api/v2/effectiveness/calculate",
        json={
            "session_id": "eff_session_1",
            "user_id": "eff_user",
            "goal": "relaxation",
            "measurements": [
                {
                    "timestamp": "2026-04-08T00:00:00+00:00",
                    "hrv_rmssd": 45.0,
                    "hrv_sdnn": 56.0,
                    "stress_index": 45.0,
                    "coherence_ratio": 0.45,
                    "alpha_power": 16.0,
                    "theta_power": 10.0,
                    "entrainment_ratio": 0.72,
                    "is_entrained": True,
                },
                {
                    "timestamp": "2026-04-08T00:01:00+00:00",
                    "hrv_rmssd": 48.0,
                    "hrv_sdnn": 58.0,
                    "stress_index": 42.0,
                    "coherence_ratio": 0.5,
                    "alpha_power": 17.5,
                    "theta_power": 11.0,
                    "entrainment_ratio": 0.78,
                    "is_entrained": True,
                },
            ],
            "session_data": {"duration_s": 600, "target_duration_s": 600, "completed": True},
        },
    )
    assert score.status_code == 200
    score_data = score.json()
    assert 0 <= score_data["overall_score"] <= 100
    assert score_data["session_id"] == "eff_session_1"
    assert "metrics" in score_data

    session = client.get("/api/v2/effectiveness/session/eff_session_1")
    assert session.status_code == 200
    assert session.json()["session_id"] == "eff_session_1"

    missing = client.get("/api/v2/effectiveness/session/secret_id_404")
    assert missing.status_code == 404
    assert missing.json()["detail"] == "Session score not found"
    assert "secret_id_404" not in missing.json()["detail"]

    stats = client.get("/api/v2/effectiveness/statistics/eff_user")
    assert stats.status_code == 200
    assert stats.json()["session_count"] >= 1

    # Reject JSON boolean on BaselineRequest numeric fields (HTTP 422).
    bool_baseline = client.post(
        "/api/v2/effectiveness/baseline",
        json={"user_id": "eff_user", "hrv_rmssd": True},
    )
    assert bool_baseline.status_code == 422

    # Reject JSON booleans, negative durations/pauses and overflowing duration_minutes (HTTP 400).
    for bad_payload in [
        {"session_id": "bad_b1", "user_id": "u", "measurements": [{"hrv_rmssd": True}]},
        {"session_id": "bad_b2", "user_id": "u", "session_data": {"pause_count": True}},
        {"session_id": "bad_n1", "user_id": "u", "session_data": {"duration_s": -10}},
        {"session_id": "bad_n2", "user_id": "u", "session_data": {"pause_count": -1}},
        {"session_id": "bad_ov", "user_id": "u", "session_data": {"duration_minutes": 1e308}},
    ]:
        bad_resp = client.post("/api/v2/effectiveness/calculate", json=bad_payload)
        assert bad_resp.status_code == 400

    # Large finite measurements must not overflow _mean or change_percent into HTTP 500.
    client.post(
        "/api/v2/effectiveness/baseline",
        json={"user_id": "eff_user", "hrv_rmssd": 1e-10},
    )
    huge = client.post(
        "/api/v2/effectiveness/calculate",
        json={
            "session_id": "eff_huge",
            "user_id": "eff_user",
            "measurements": [{"hrv_rmssd": 1e308}, {"hrv_rmssd": 1e308}],
            "session_data": {"duration_s": 600, "target_duration_s": 600, "completed": True},
        },
    )
    assert huge.status_code == 200
    assert huge.json()["metrics"]["hrv_improvement"]["change_percent"] is None


def test_gamma_static_catalogues(client: TestClient) -> None:
    """List supported gamma options and distinguish a missing preset."""
    assert client.get("/api/v2/gamma/modalities").json()["modalities"]
    assert client.get("/api/v2/gamma/audio-methods").json()["methods"]
    assert client.get("/api/v2/gamma/visual-patterns").json()["patterns"]
    contras = client.get("/api/v2/gamma/contraindications")
    assert contras.status_code == 200
    assert isinstance(contras.json(), list)
    valid = client.get("/api/v2/gamma/presets/genus_40hz")
    assert valid.status_code == 200
    assert valid.json()["config"]["frequency_hz"] == 40.0
    assert client.get("/api/v2/gamma/presets/does_not_exist").status_code == 404


def test_gamma_custom_config_update_and_visual_frame(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Check preset overrides, live output and synchronised reads of session data."""
    gamma_compat._gamma_services.pop("test_user", None)
    # No active session: state/update/visual-frame/audio-params report inactive.
    assert client.get("/api/v2/gamma/session/state").json()["active_session"] is False
    assert client.post("/api/v2/gamma/session/update").json()["active_session"] is False
    assert client.get("/api/v2/gamma/session/visual-frame").json()["active"] is False
    assert client.get("/api/v2/gamma/session/audio-params").json()["active"] is False
    # Reject boolean numeric config values and non-positive frequencies (HTTP 400).
    for bad_cfg in (
        {"frequency_hz": True},
        {"frequency_hz": 0.0},
        {"frequency_hz": -5.0},
        {"duration_min": True},
    ):
        bad = client.post("/api/v2/gamma/safety-check", json={"custom_config": bad_cfg})
        assert bad.status_code == 400
    # A custom config (no preset) starts a session; update + visual-frame then work.
    start = client.post(
        "/api/v2/gamma/session/start", json={"custom_config": {"frequency_hz": 40.0}}
    )
    assert start.status_code == 200
    # A custom_config merges onto the genus_40hz base (which seeds the id), so the
    # frequency override lands while the preset id is inherited.
    assert start.json()["config"]["frequency_hz"] == 40.0
    assert client.post("/api/v2/gamma/session/update").json()["active_session"] is True
    frame = client.get("/api/v2/gamma/session/visual-frame?timestamp=1.0")
    assert frame.status_code == 200
    assert frame.json()["active"] is True
    assert 0.0 <= frame.json()["frame"]["brightness"] <= 1.0
    client.post("/api/v2/gamma/session/stop")

    # Verify visual frame, audio parameters, and session history read under self._lock.
    svc = gamma_compat.GammaCompatibilityService()
    svc.start_session(preset_id="genus_40hz")
    svc.stop_session()
    svc.start_session(preset_id="genus_40hz")
    gamma_lock = _HoldTrackingRLock()
    monkeypatch.setattr(svc, "_lock", gamma_lock)
    assert svc._active_session is not None

    class _LockCheckedConfig(dict[str, Any]):
        def __getitem__(self, key: str) -> Any:
            gamma_lock.assert_held()
            return super().__getitem__(key)

    class _LockCheckedHistory(list[dict[str, Any]]):
        def __getitem__(self, index: Any) -> Any:
            gamma_lock.assert_held()
            return super().__getitem__(index)

    svc._active_session.config = _LockCheckedConfig(svc._active_session.config)
    svc._history = _LockCheckedHistory(svc._history)
    assert svc.get_visual_frame(timestamp=1.0) is not None
    assert gamma_lock.hold_count == 1
    assert svc.get_audio_parameters() is not None
    assert gamma_lock.hold_count == 2
    assert len(svc.get_session_history()) == 1
    assert gamma_lock.hold_count == 3

    # Verify per-account gamma service erasure.
    assert gamma_compat.erase_user_data("erase_absent_gamma") == 0
    gamma_compat._get_gamma_service("erase_target_gamma")
    assert gamma_compat.erase_user_data("erase_target_gamma") == 1
    assert gamma_compat.erase_user_data("erase_target_gamma") == 0


def test_gamma_start_blocked_by_contraindication(client: TestClient) -> None:
    """Refuse to start a session with a reported contraindication."""
    gamma_compat._gamma_services.pop("test_user", None)
    blocked = client.post(
        "/api/v2/gamma/session/start",
        json={"preset_id": "genus_40hz", "user_conditions": ["epilepsy"]},
    )
    assert blocked.status_code == 400


def test_eeg_bands_summary_and_disconnect(client: TestClient) -> None:
    """Read band data and the final recording summary before disconnecting."""
    eeg_compat._eeg_services.pop("test_user", None)
    assert client.get("/api/v2/eeg/bands").json()["bands"]
    # No device connected: start is rejected and summary/stop report no session.
    assert (
        client.post("/api/v2/eeg/session/start", json={"target_frequency": 10.0}).status_code == 400
    )
    assert client.get("/api/v2/eeg/session/summary").json()["active_session"] is False
    assert client.post("/api/v2/eeg/session/stop").status_code == 400
    client.post("/api/v2/eeg/connect", json={"device_type": "simulated"})
    client.post("/api/v2/eeg/session/start", json={"target_frequency": 10.0})
    assert client.get("/api/v2/eeg/session/summary").json()["active_session"] is True
    client.post("/api/v2/eeg/session/stop")
    last = client.get("/api/v2/eeg/session/summary")
    assert last.json()["summary"]["is_active"] is False
    assert client.post("/api/v2/eeg/disconnect").json()["success"] is True
    assert client.get("/api/v2/eeg/devices").json()["connected"] is False


def test_eeg_invalid_device_rejected(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject an unknown device and verify synchronised connection and recording checks."""
    eeg_compat._eeg_services.pop("test_user", None)
    assert (
        client.post("/api/v2/eeg/connect", json={"device_type": "nonexistent"}).status_code == 400
    )

    # Verify is_connected and is_recording acquire self._lock.
    eeg_svc = eeg_compat.EEGCompatibilityService()
    eeg_lock = _HoldTrackingRLock()
    monkeypatch.setattr(eeg_svc, "_lock", eeg_lock)
    assert eeg_svc.is_connected() is False
    assert eeg_lock.hold_count == 1
    assert eeg_svc.is_recording() is False
    assert eeg_lock.hold_count == 2

    # Exercise per-account EEG service erasure.
    assert eeg_compat.erase_user_data("erase_absent_eeg") == 0
    eeg_compat._get_eeg_service("erase_target_eeg")
    assert eeg_compat.erase_user_data("erase_target_eeg") == 1
    assert eeg_compat.erase_user_data("erase_target_eeg") == 0


def test_effectiveness_levels_and_goals(client: TestClient) -> None:
    """List both scoring levels and supported session goals."""
    assert client.get("/api/v2/effectiveness/levels").json()["levels"]
    assert client.get("/api/v2/effectiveness/goals").json()["goals"]


@pytest.mark.usefixtures("empty_score_history")
def test_effectiveness_trend_over_multiple_sessions(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Check score history across multiple sessions and a repeated calculation."""
    # A caller with no stored baseline or sessions reads empty defaults.
    assert client.get("/api/v2/effectiveness/baseline/nobody").json()["has_baseline"] is False
    assert client.get("/api/v2/effectiveness/statistics/nobody").json()["session_count"] == 0
    grant_biometrics("test_user")
    for i in range(4):
        payload = {
            "session_id": f"trend_{i}",
            "user_id": "ignored",
            "goal": "relaxation",
            "measurements": [
                {
                    "hrv_rmssd": 40.0 + 5.0 * i,
                    "hrv_sdnn": 50.0,
                    "stress_index": 60.0 - 5.0 * i,
                    "coherence_ratio": 0.3 + 0.05 * i,
                    "alpha_power": 12.0,
                    "theta_power": 8.0,
                    "entrainment_ratio": 0.5 + 0.1 * i,
                    "is_entrained": True,
                }
            ],
            "session_data": {"duration_s": 600, "target_duration_s": 600, "completed": True},
        }
        assert client.post("/api/v2/effectiveness/calculate", json=payload).status_code == 200
    stats = client.get("/api/v2/effectiveness/statistics/whoever").json()
    assert stats["session_count"] == 4
    assert stats["trend"] in {"improving", "declining", "stable"}
    assert "level_distribution" in stats

    # Re-calculating an existing session_id must update in place without inflating session_count.
    recalc = client.post(
        "/api/v2/effectiveness/calculate",
        json={
            "session_id": "trend_0",
            "user_id": "ignored",
            "goal": "relaxation",
            "measurements": [{"hrv_rmssd": 55.0, "stress_index": 35.0, "entrainment_ratio": 0.9}],
            "session_data": {"duration_s": 600, "target_duration_s": 600, "completed": True},
        },
    )
    assert recalc.status_code == 200
    after_recalc = client.get("/api/v2/effectiveness/statistics/whoever").json()
    assert after_recalc["session_count"] == 4


def test_gamma_pause_resume_edge_cases(client: TestClient) -> None:
    """Check pause and resume requests outside a valid state transition."""
    gamma_compat._gamma_services.pop("test_user", None)
    client.post("/api/v2/gamma/session/start", json={"preset_id": "genus_40hz"})
    # Resume on a live (never-paused) session is a no-op reporting the live status.
    assert client.post("/api/v2/gamma/session/resume").json()["status"] == "active"
    assert client.post("/api/v2/gamma/session/pause").json()["status"] == "paused"
    # Pausing an already-paused session is idempotent.
    assert client.post("/api/v2/gamma/session/pause").json()["status"] == "paused"
    # Stopping while paused folds the paused interval into the total.
    assert client.post("/api/v2/gamma/session/stop").json()["status"] == "completed"


def test_gamma_safety_warnings_and_unknown_preset(client: TestClient) -> None:
    """Distinguish warnings about settings from an unknown preset."""
    gamma_compat._gamma_services.pop("test_user", None)
    # A contraindicated condition with visual stimulation is reported (not blocked
    # at the check stage) and flips ``safe`` to False.
    warned = client.post("/api/v2/gamma/safety-check", json={"user_conditions": ["epilepsy"]})
    assert warned.status_code == 200
    assert warned.json()["safe"] is False
    # A session longer than 60 minutes emits a supervision warning.
    long_session = client.post(
        "/api/v2/gamma/safety-check", json={"custom_config": {"duration_min": 90}}
    )
    assert long_session.status_code == 200
    assert any("60 minutes" in warning for warning in long_session.json()["warnings"])
    # A frequency above the 45 Hz GENUS evidence base emits its own warning.
    high_freq = client.post(
        "/api/v2/gamma/safety-check", json={"custom_config": {"frequency_hz": 50.0}}
    )
    assert high_freq.status_code == 200
    assert any("45 Hz" in warning for warning in high_freq.json()["warnings"])
    # An unknown preset resolves to a 404 through the safety-check path too.
    assert client.post("/api/v2/gamma/safety-check", json={"preset_id": "nope"}).status_code == 404


def test_gamma_resume_without_paused_timestamp_is_safe() -> None:
    """Resume without subtracting an unknown pause duration."""
    service = gamma_compat.GammaCompatibilityService()
    service.start_session(preset_id="genus_40hz")
    assert service._active_session is not None
    # Force the defensive state of a paused session missing its paused-at stamp;
    # resume must not apply a negative time adjustment.
    service._active_session.status = "paused"
    service._active_session.paused_at = None
    assert service.resume_session()["status"] == "active"


def test_gamma_contraindication_list_non_list_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """Return no contraindications when the protocol entry is malformed."""
    # A malformed GENUS contraindications value degrades to an empty list rather
    # than raising.
    monkeypatch.setitem(GENUS_PROTOCOL, "contraindications", "not-a-list")
    assert gamma_compat.GammaCompatibilityService.get_contraindication_list() == []


def test_gamma_state_while_paused_reports_elapsed(client: TestClient) -> None:
    """Read elapsed time while a gamma session remains paused."""
    gamma_compat._gamma_services.pop("test_user", None)
    client.post("/api/v2/gamma/session/start", json={"preset_id": "genus_40hz"})
    client.post("/api/v2/gamma/session/pause")
    # Reading state while paused exercises the paused-interval elapsed adjustment.
    state = client.get("/api/v2/gamma/session/state")
    assert state.status_code == 200
    assert state.json()["state"]["status"] == "paused"
    assert state.json()["state"]["elapsed_seconds"] >= 0.0
    client.post("/api/v2/gamma/session/stop")


def _stored_score(session_id: str, value: float) -> effectiveness_compat.StoredEffectivenessScore:
    return effectiveness_compat.StoredEffectivenessScore(
        session_id=session_id,
        user_id="trend_u",
        overall_score=value,
        level="minimal",
        confidence=0.5,
        metrics={},
        weights_used={},
        calculation_time=effectiveness_compat._now(),
        data_quality="poor",
        recommendations=[],
    )


def _stats_for(values: list[float]) -> dict[str, Any]:
    svc = effectiveness_compat.EffectivenessCompatibilityService()
    for i, value in enumerate(values):
        session_id = f"s{i}"
        svc._session_scores[("trend_u", session_id)] = _stored_score(session_id, value)
        svc._user_sessions.setdefault("trend_u", []).append(session_id)
    return svc.get_user_statistics("trend_u")


def test_effectiveness_goal_key_and_data_quality_tiers() -> None:
    """Map gamma to focus and classify data quality by measurement count."""
    svc = effectiveness_compat.EffectivenessCompatibilityService
    assert svc._goal_key("gamma") == "focus"
    assert svc._goal_key("focus") == "focus"
    assert svc._goal_key(None) is None
    assert svc._data_quality(12) == "excellent"
    assert svc._data_quality(6) == "good"
    assert svc._data_quality(3) == "fair"
    assert svc._data_quality(1) == "poor"


def test_effectiveness_incomplete_session_scales_completion() -> None:
    """Check the completion adjustment for an unfinished session of equal length."""
    aggregate = effectiveness_compat.EffectivenessCompatibilityService._aggregate_measurements
    complete = aggregate([], {"duration_s": 300, "target_duration_s": 600, "completed": True})
    incomplete = aggregate([], {"duration_s": 300, "target_duration_s": 600, "completed": False})
    # An incomplete session scales its completion fraction down by 0.8.
    assert incomplete.completion_pct == pytest.approx(complete.completion_pct * 0.8)


def test_effectiveness_statistics_trend_branches() -> None:
    """Distinguish rising, falling, stable and insufficient score histories."""
    assert _stats_for([10.0, 10.0, 90.0, 90.0, 90.0])["trend"] == "improving"
    assert _stats_for([90.0, 90.0, 10.0, 10.0, 10.0])["trend"] == "declining"
    assert _stats_for([50.0, 50.0, 50.0])["trend"] == "stable"
    assert _stats_for([50.0, 50.0])["trend"] == "insufficient_data"
    assert _stats_for([])["trend"] == "unknown"
    svc = effectiveness_compat.EffectivenessCompatibilityService()
    svc.calculate_session_effectiveness("s0", "trend_u", [{"hrv_rmssd": 55.0}], {"duration_s": 600})
    assert svc.get_user_statistics("trend_u", limit=0)["session_count"] == 0
    assert svc.get_user_statistics("trend_u", limit=1)["session_count"] == 1


def test_effectiveness_set_baseline_preserves_existing_timestamp() -> None:
    """Retain a caller's original time when it supplied a stamped baseline."""
    svc = effectiveness_compat.EffectivenessCompatibilityService()
    stamped = effectiveness_compat.StoredBaseline(timestamp=effectiveness_compat._now())
    original = stamped.timestamp
    svc.set_baseline("baseline_u", stamped)
    stored = svc.get_baseline("baseline_u")
    assert stored is not None and stored.timestamp is original


def test_effectiveness_forgetting_reads_the_service_under_lock() -> None:
    """Observe a single acquisition of the real service lock and preserve a second owner."""
    operations: list[str] = []
    forget = effectiveness_compat.forget_effectiveness

    def observe(frame: FrameType, event: str, arg: object) -> None:
        """Count completed context-manager operations on this lock in the caller."""
        if (
            frame.f_code is forget.__code__
            and event == "c_return"
            and getattr(arg, "__self__", None) is effectiveness_compat._SERVICE_LOCK
        ):
            operations.append(getattr(arg, "__name__", ""))

    with isolated_scores("forget_u", "keep_u"), Session() as db:
        service = effectiveness_compat._get_effectiveness_service()
        service.set_baseline("forget_u", effectiveness_compat.StoredBaseline())
        for owner, session, rmssd in (
            ("forget_u", "s1", 50.0),
            ("forget_u", "s2", 52.0),
            ("keep_u", "keep_s1", 48.0),
        ):
            service.calculate_session_effectiveness(
                session, owner, [{"hrv_rmssd": rmssd}], {"duration_s": 300}
            )
        previous = sys.getprofile()
        sys.setprofile(observe)
        try:
            assert forget("forget_u", db) == 3
        finally:
            sys.setprofile(previous)
        assert operations == ["__enter__", "__exit__"]
        assert service.get_baseline("forget_u") is None
        assert service.get_session_score("forget_u", "s1") is None
        assert service.get_session_score("forget_u", "s2") is None
        assert service.get_session_score("keep_u", "keep_s1") is not None
        assert forget("forget_u", db) == 0
