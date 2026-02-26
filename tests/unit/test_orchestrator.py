# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

import threading
import time
from unittest.mock import MagicMock

import pytest

from fluctara.sessions.models import SessionGoal, SessionState, StartSessionRequest
from fluctara.sessions.orchestrator import SessionOrchestrator


def _default_config(**overrides) -> StartSessionRequest:
    defaults = {
        "goal": SessionGoal.RELAX,
        "baseline_duration_s": 0.05,
        "target_duration_s": 0.1,
        "cooldown_s": 0.05,
    }
    defaults.update(overrides)
    return StartSessionRequest(**defaults)


def _mock_evs():
    evs = MagicMock()
    evs.add_sample = MagicMock(return_value=None)
    evs.add_baseline_sample = MagicMock()
    evs.start_baseline = MagicMock()
    evs.finalize_baseline = MagicMock(return_value={"alpha": 0.5, "theta": 0.3})
    evs.set_target = MagicMock()
    evs.session_summary = MagicMock(
        return_value={"grade": "B", "avg_score": 55.0, "peak_score": 72.0}
    )
    evs.reset = MagicMock()
    return evs


def _mock_coordinator():
    coord = MagicMock()
    coord.configure = MagicMock()
    coord.start = MagicMock()
    coord.stop = MagicMock()
    coord.on_data = MagicMock(return_value=None)
    return coord


def _mock_outcome_tracker():
    tracker = MagicMock()
    tracker.list_recent = MagicMock(return_value=[])
    tracker.record = MagicMock(
        return_value=MagicMock(
            evs_grade="B",
            evs_peak=72.0,
            duration_s=60.0,
            adaptation_count=0,
            hrv_metrics=None,
        )
    )
    return tracker


def _mock_recommender():
    rec = MagicMock()
    rec.recommend = MagicMock(
        return_value=[{"protocol_id": "deep_focus", "reason": "Strong EVS", "confidence": 0.8}]
    )
    rec.session_insights = MagicMock(
        return_value={"strengths": ["Good"], "improvements": [], "next_steps": []}
    )
    return rec


def _eeg_data():
    return {"eeg_channels": [[0.5, 0.6, 0.7]]}


# -- State lifecycle --


def test_initial_state_is_idle():
    orch = SessionOrchestrator()
    assert orch.state == SessionState.IDLE
    assert orch.session_id is None


def test_start_transitions_to_baseline():
    orch = SessionOrchestrator()
    result = orch.start(_default_config())
    assert result["state"] == "baseline"
    assert orch.state == SessionState.BASELINE
    assert result["session_id"] is not None


def test_start_from_non_idle_raises():
    orch = SessionOrchestrator()
    orch.start(_default_config())
    with pytest.raises(RuntimeError, match="Cannot start from state baseline"):
        orch.start(_default_config())


def test_baseline_feeds_evs_samples():
    orch = SessionOrchestrator()
    evs = _mock_evs()
    orch.configure(evs=evs)
    orch.start(_default_config(baseline_duration_s=999))
    orch.tick(_eeg_data())
    assert evs.add_baseline_sample.call_count == 3


def test_baseline_completes_after_duration():
    orch = SessionOrchestrator()
    evs = _mock_evs()
    coord = _mock_coordinator()
    orch.configure(evs=evs, coordinator=coord)
    orch.start(_default_config(baseline_duration_s=0.01))
    time.sleep(0.02)
    event = orch.tick(_eeg_data())
    assert event["state"] == "adapting"
    assert orch.state == SessionState.ADAPTING
    evs.finalize_baseline.assert_called_once()


def test_baseline_stores_powers():
    orch = SessionOrchestrator()
    evs = _mock_evs()
    orch.configure(evs=evs, coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    assert orch._baseline_powers == {"alpha": 0.5, "theta": 0.3}


def test_protocol_auto_selection_from_goal():
    orch = SessionOrchestrator()
    orch.configure(coordinator=_mock_coordinator())
    orch.start(_default_config(goal=SessionGoal.FOCUS, baseline_duration_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    assert orch._protocol_id == "deep_focus"


def test_protocol_explicit_selection():
    orch = SessionOrchestrator()
    orch.configure(coordinator=_mock_coordinator())
    orch.start(_default_config(protocol_id="custom_proto", baseline_duration_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    assert orch._protocol_id == "custom_proto"


def test_protocol_selection_via_recommender():
    orch = SessionOrchestrator()
    rec = _mock_recommender()
    tracker = _mock_outcome_tracker()
    orch.configure(
        coordinator=_mock_coordinator(),
        recommender=rec,
        outcome_tracker=tracker,
    )
    orch.start(_default_config(baseline_duration_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    assert orch._protocol_id == "deep_focus"
    rec.recommend.assert_called_once()


def test_adapting_to_entraining_on_first_evs():
    orch = SessionOrchestrator()
    evs = _mock_evs()
    evs.add_sample = MagicMock(return_value={"evs_score": 42.0})
    orch.configure(evs=evs, coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=0.01, target_duration_s=999))
    time.sleep(0.02)
    orch.tick(_eeg_data())  # baseline -> adapting
    event = orch.tick(_eeg_data())  # adapting -> entraining
    assert event["state"] == "entraining"
    assert event["evs_score"] == 42.0
    assert orch.state == SessionState.ENTRAINING


def test_entraining_records_evs_scores():
    orch = SessionOrchestrator()
    evs = _mock_evs()
    call_count = [0]
    scores = [None, {"evs_score": 50.0}, {"evs_score": 65.0}]

    def add_sample_side_effect(v):
        idx = min(call_count[0], len(scores) - 1)
        call_count[0] += 1
        return scores[idx]

    evs.add_sample = MagicMock(side_effect=add_sample_side_effect)
    orch.configure(evs=evs, coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=0.01, target_duration_s=999))
    time.sleep(0.02)
    orch.tick({"eeg_channels": [[0.5]]})  # baseline -> adapting
    orch.tick({"eeg_channels": [[0.5]]})  # adapting -> entraining (score=50)
    orch.tick({"eeg_channels": [[0.5]]})  # entraining (score=65)
    assert len(orch._evs_scores) >= 1


def test_entraining_counts_adaptations():
    orch = SessionOrchestrator()
    coord = _mock_coordinator()
    coord.on_data = MagicMock(return_value={"action": "adjust_frequency:12"})
    evs = _mock_evs()
    evs.add_sample = MagicMock(return_value={"evs_score": 50.0})
    orch.configure(evs=evs, coordinator=coord)
    orch.start(_default_config(baseline_duration_s=0.01, target_duration_s=999))
    time.sleep(0.02)
    orch.tick(_eeg_data())  # baseline -> adapting
    orch.tick(_eeg_data())  # adapting -> entraining
    orch.tick(_eeg_data())  # entraining + adaptation
    assert orch._adaptation_count >= 1


def test_entraining_to_cooldown_after_duration():
    orch = SessionOrchestrator()
    evs = _mock_evs()
    evs.add_sample = MagicMock(return_value={"evs_score": 50.0})
    coord = _mock_coordinator()
    orch.configure(evs=evs, coordinator=coord)
    orch.start(_default_config(baseline_duration_s=0.01, target_duration_s=0.02, cooldown_s=999))
    time.sleep(0.02)
    orch.tick(_eeg_data())  # baseline -> adapting
    orch.tick(_eeg_data())  # adapting -> entraining
    time.sleep(0.03)
    event = orch.tick(_eeg_data())  # entraining -> cooldown
    assert event["state"] == "cooldown"
    assert orch.state == SessionState.COOLDOWN
    coord.stop.assert_called_once()


def test_cooldown_to_complete():
    orch = SessionOrchestrator()
    evs = _mock_evs()
    evs.add_sample = MagicMock(return_value={"evs_score": 50.0})
    orch.configure(evs=evs, coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=0.01, target_duration_s=0.01, cooldown_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())  # baseline -> adapting
    orch.tick(_eeg_data())  # adapting -> entraining
    time.sleep(0.02)
    orch.tick(_eeg_data())  # entraining -> cooldown
    time.sleep(0.02)
    event = orch.tick(_eeg_data())  # cooldown -> complete
    assert event["state"] == "complete"
    assert "evs_grade" in event
    assert orch.state == SessionState.IDLE  # cleanup resets to idle


# -- Abort --


def test_abort_from_entraining():
    orch = SessionOrchestrator()
    evs = _mock_evs()
    evs.add_sample = MagicMock(return_value={"evs_score": 50.0})
    orch.configure(evs=evs, coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=0.01, target_duration_s=999))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    orch.tick(_eeg_data())
    summary = orch.abort()
    assert summary["state"] == "complete"
    assert summary["aborted"] is True
    assert orch.state == SessionState.IDLE


def test_abort_from_idle_is_noop():
    orch = SessionOrchestrator()
    result = orch.abort()
    assert result["state"] == "idle"


# -- Status and telemetry --


def test_status_reflects_state():
    orch = SessionOrchestrator()
    s = orch.status()
    assert s["state"] == "idle"
    assert s["session_id"] is None
    orch.start(_default_config())
    s = orch.status()
    assert s["state"] == "baseline"
    assert s["session_id"] is not None


def test_telemetry_accumulates():
    orch = SessionOrchestrator()
    orch.configure(coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=999))
    orch.tick(_eeg_data())
    orch.tick(_eeg_data())
    tel = orch.telemetry(10)
    assert len(tel) == 2
    assert all(e["state"] == "baseline" for e in tel)


# -- Finalization with persistence --


def test_finalize_records_outcome():
    orch = SessionOrchestrator()
    evs = _mock_evs()
    evs.add_sample = MagicMock(return_value={"evs_score": 60.0})
    tracker = _mock_outcome_tracker()
    orch.configure(
        evs=evs,
        coordinator=_mock_coordinator(),
        outcome_tracker=tracker,
    )
    orch.start(_default_config(baseline_duration_s=0.01, target_duration_s=0.01, cooldown_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    orch.tick(_eeg_data())
    time.sleep(0.02)
    orch.tick(_eeg_data())
    time.sleep(0.02)
    orch.tick(_eeg_data())
    tracker.record.assert_called_once()


def test_finalize_includes_recommendations():
    orch = SessionOrchestrator()
    evs = _mock_evs()
    evs.add_sample = MagicMock(return_value={"evs_score": 60.0})
    rec = _mock_recommender()
    tracker = _mock_outcome_tracker()
    orch.configure(
        evs=evs,
        coordinator=_mock_coordinator(),
        outcome_tracker=tracker,
        recommender=rec,
    )
    orch.start(_default_config(baseline_duration_s=0.01, target_duration_s=0.01, cooldown_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    orch.tick(_eeg_data())
    time.sleep(0.02)
    orch.tick(_eeg_data())
    time.sleep(0.02)
    summary = orch.tick(_eeg_data())
    assert summary["state"] == "complete"
    assert len(summary["recommendations"]) > 0
    assert "strengths" in summary["insights"]


# -- Graceful degradation --


def test_graceful_without_evs():
    orch = SessionOrchestrator()
    orch.configure(coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=0.01, target_duration_s=0.01, cooldown_s=0.01))
    time.sleep(0.02)
    event = orch.tick(_eeg_data())
    assert event["state"] in ("adapting", "baseline")


def test_graceful_without_any_subsystems():
    orch = SessionOrchestrator()
    orch.start(_default_config(baseline_duration_s=0.01))
    time.sleep(0.02)
    event = orch.tick(_eeg_data())
    assert event is not None


# -- Device fallback --


def test_synthetic_device_fallback():
    orch = SessionOrchestrator()
    dm = MagicMock()
    dm.connect = MagicMock(return_value={"device_id": "test123"})
    orch.configure(device_manager=dm)
    orch.start(_default_config(device_type="nonexistent_device"))
    dm.connect.assert_called_once()


# -- Thread safety --


def test_thread_safety():
    orch = SessionOrchestrator()
    orch.configure(coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=999))

    errors = []

    def worker():
        try:
            for _ in range(20):
                orch.tick(_eeg_data())
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors


def test_telemetry_capped():
    orch = SessionOrchestrator()
    orch.start(_default_config(baseline_duration_s=999))
    for _ in range(SessionOrchestrator.MAX_TELEMETRY + 100):
        orch.tick(_eeg_data())
    assert len(orch._telemetry) <= SessionOrchestrator.MAX_TELEMETRY
