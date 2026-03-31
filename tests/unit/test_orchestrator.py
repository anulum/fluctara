# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Orchestrator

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


# -- Subsystem wiring: Lazarus in tick --


def _get_to_entraining(orch):
    """Drive orchestrator to ENTRAINING state."""
    evs = _mock_evs()
    evs.add_sample = MagicMock(return_value={"evs_score": 50.0, "beat_hz": 10.0})
    orch.configure(evs=evs, coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=0.01, target_duration_s=999))
    time.sleep(0.02)
    orch.tick(_eeg_data())  # baseline → adapting
    orch.tick(_eeg_data())  # adapting → entraining
    return evs


def test_lazarus_called_in_entraining():
    orch = SessionOrchestrator()
    lazarus = MagicMock()
    lazarus.session = MagicMock()  # active session
    lazarus.update = MagicMock(return_value={"phase": 0.5, "coherence": 0.7})
    orch.configure(lazarus=lazarus)
    _get_to_entraining(orch)
    event = orch.tick({"eeg_channels": [[0.5]], "coherence": 0.6})
    lazarus.update.assert_called()
    assert "lazarus" in event


def test_lazarus_not_called_when_no_session():
    orch = SessionOrchestrator()
    lazarus = MagicMock()
    lazarus.session = None  # no active healing session
    orch.configure(lazarus=lazarus)
    _get_to_entraining(orch)
    event = orch.tick(_eeg_data())
    lazarus.update.assert_not_called()
    assert "lazarus" not in event


def test_vibrana_called_in_entraining():
    orch = SessionOrchestrator()
    vibrana = MagicMock()
    vibrana.sync_with_entrainment = MagicMock(
        return_value={"animation_rate": 8.5, "pattern": "flower_of_life"}
    )
    orch.configure(vibrana=vibrana)
    _get_to_entraining(orch)
    event = orch.tick(_eeg_data())
    vibrana.sync_with_entrainment.assert_called()
    assert "vibrana" in event


def test_spaceweather_in_entraining_telemetry():
    from fluctara.spaceweather.engine import SpaceWeatherEngine

    orch = SessionOrchestrator()
    sw = SpaceWeatherEngine()
    orch.configure(spaceweather=sw)
    _get_to_entraining(orch)
    event = orch.tick(_eeg_data())
    assert "spaceweather" in event
    assert "kp" in event["spaceweather"]
    assert "schumann_hz" in event["spaceweather"]


def test_cgm_in_entraining_with_readings():
    from fluctara.devices.metabolic.cgm_reports import CGMReportEngine

    orch = SessionOrchestrator()
    orch.configure(cgm=CGMReportEngine())
    _get_to_entraining(orch)
    event = orch.tick(
        {
            "eeg_channels": [[0.5]],
            "cgm_readings": [
                {"value_mg_dl": 100.0, "timestamp": "2026-03-31T12:00:00Z"},
                {"value_mg_dl": 110.0, "timestamp": "2026-03-31T12:15:00Z"},
            ],
        }
    )
    assert "cgm" in event
    assert event["cgm"]["action"] == "continue"


def test_cgm_in_entraining_without_readings():
    from fluctara.devices.metabolic.cgm_reports import CGMReportEngine

    orch = SessionOrchestrator()
    orch.configure(cgm=CGMReportEngine())
    _get_to_entraining(orch)
    event = orch.tick(_eeg_data())  # no cgm_readings in data
    assert "cgm" not in event  # omitted when no readings


# -- Subsystem wiring: finalize insights --


def _run_full_session(orch, **extra_config):
    """Drive orchestrator through complete lifecycle."""
    evs = _mock_evs()
    evs.add_sample = MagicMock(return_value={"evs_score": 60.0})
    orch.configure(evs=evs, coordinator=_mock_coordinator(), **extra_config)
    orch.start(
        _default_config(
            baseline_duration_s=0.01,
            target_duration_s=0.01,
            cooldown_s=0.01,
        )
    )
    time.sleep(0.02)
    orch.tick(_eeg_data())  # baseline → adapting
    orch.tick(_eeg_data())  # adapting → entraining
    time.sleep(0.02)
    orch.tick(_eeg_data())  # entraining → cooldown
    time.sleep(0.02)
    return orch.tick(_eeg_data())  # cooldown → complete


def test_finalize_temporal_evs_trend():
    orch = SessionOrchestrator()
    temporal = MagicMock()
    temporal.ingest = MagicMock()
    temporal.detect_trend = MagicMock(return_value={"slope": 0.3, "direction": "up"})
    summary = _run_full_session(orch, temporal=temporal)
    assert summary["state"] == "complete"
    temporal.ingest.assert_called()
    temporal.detect_trend.assert_called_once_with("evs_score")
    assert "evs_trend" in summary["insights"]


def test_finalize_atlas_chakra_insights():
    orch = SessionOrchestrator()
    atlas = MagicMock()
    atlas.scpn_layer_to_chakra = MagicMock(
        side_effect=lambda layer: {"name": f"chakra_{layer}"} if layer <= 7 else None
    )
    summary = _run_full_session(orch, atlas=atlas)
    assert "chakra_activations" in summary["insights"]
    assert len(summary["insights"]["chakra_activations"]) == 7


def test_finalize_sleep_circadian():
    orch = SessionOrchestrator()
    sleep = MagicMock()
    sleep.circadian_recommend = MagicMock(
        return_value={"optimal_time": "22:00", "chronotype": "moderate_evening"}
    )
    summary = _run_full_session(orch, sleep=sleep)
    sleep.circadian_recommend.assert_called_once_with("default")
    assert "circadian_recommendation" in summary["insights"]


def test_finalize_wellness_risk():
    orch = SessionOrchestrator()
    wellness = MagicMock()
    wellness.assess_risk = MagicMock(return_value={"risk_level": "low", "score": 0.15})
    summary = _run_full_session(orch, wellnessai=wellness)
    wellness.assess_risk.assert_called_once_with("default")
    assert "wellness_risk" in summary["insights"]


def test_finalize_predictive_forecast():
    orch = SessionOrchestrator()
    predictive = MagicMock()
    predictive.forecast_outcome = MagicMock(return_value={"predicted_evs": 65.0})
    summary = _run_full_session(orch, predictive=predictive)
    predictive.forecast_outcome.assert_called_once()
    assert "predicted_next_evs" in summary["insights"]


def test_finalize_gamification_xp():
    orch = SessionOrchestrator()
    gam = MagicMock()
    gam.award_session_xp = MagicMock(return_value={"xp": 120, "level_up": False})
    summary = _run_full_session(orch, gamification=gam)
    gam.award_session_xp.assert_called_once()
    assert "xp_awarded" in summary["insights"]


def test_finalize_spaceweather_snapshot():
    from fluctara.spaceweather.engine import SpaceWeatherEngine

    orch = SessionOrchestrator()
    summary = _run_full_session(orch, spaceweather=SpaceWeatherEngine())
    assert "spaceweather" in summary["insights"]
    sw = summary["insights"]["spaceweather"]
    assert "kp" in sw
    assert "schumann_hz" in sw
    assert "recommendations" in sw


def test_finalize_cgm_availability():
    from fluctara.devices.metabolic.cgm_reports import CGMReportEngine

    orch = SessionOrchestrator()
    summary = _run_full_session(orch, cgm=CGMReportEngine())
    assert summary["insights"].get("cgm_available") is True


def test_finalize_lazarus_end_session():
    orch = SessionOrchestrator()
    lazarus = MagicMock()
    lazarus.session = MagicMock()
    lazarus.end_session = MagicMock(return_value={"phases_completed": 3, "final_coherence": 0.82})
    lazarus.update = MagicMock(return_value={"phase": 0.5})
    summary = _run_full_session(orch, lazarus=lazarus)
    lazarus.end_session.assert_called_once()
    assert "lazarus" in summary["insights"]


# -- Protocol selection: all paths --


def test_protocol_voiceai_digital_twin():
    orch = SessionOrchestrator()
    voiceai = MagicMock()
    voiceai.get_twin = MagicMock(return_value={"recommended_protocol": "mood_uplift"})
    orch.configure(voiceai=voiceai, coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    assert orch._protocol_id == "mood_uplift"


def test_protocol_spaceweather_storm_override():
    from fluctara.spaceweather.engine import (
        KpIndex,
        SchumannResonance,
        SolarWind,
        SpaceWeatherEngine,
        SpaceWeatherSnapshot,
    )

    eng = SpaceWeatherEngine()
    # Force storm
    eng._cache = SpaceWeatherSnapshot(
        kp=KpIndex(value=7.0, timestamp=time.time()),
        solar_wind=SolarWind(
            speed_km_s=600, density_cm3=10, temperature_k=200000, timestamp=time.time()
        ),
        schumann=SchumannResonance(
            primary_hz=7.85, amplitude=0.4, quality=0.3, timestamp=time.time()
        ),
        cosmic_ray_flux=0.4,
        geomagnetic_activity="severe_storm",
        recommendations={},
    )
    eng._cache_time = time.monotonic()

    orch = SessionOrchestrator()
    orch.configure(spaceweather=eng, coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    assert orch._protocol_id == "grounding_earth"


def test_protocol_explicit_overrides_everything():
    """Explicit protocol_id should override VoiceAI, SpaceWeather, recommender."""
    from fluctara.spaceweather.engine import SpaceWeatherEngine

    orch = SessionOrchestrator()
    voiceai = MagicMock()
    voiceai.get_twin = MagicMock(return_value={"recommended_protocol": "x"})
    orch.configure(
        spaceweather=SpaceWeatherEngine(),
        voiceai=voiceai,
        coordinator=_mock_coordinator(),
    )
    orch.start(_default_config(protocol_id="my_custom", baseline_duration_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    assert orch._protocol_id == "my_custom"


# -- All 19 subsystem slots --


def test_all_19_subsystem_slots():
    orch = SessionOrchestrator()
    expected = [
        "_evs",
        "_bio",
        "_entrainment",
        "_coordinator",
        "_recommender",
        "_device_manager",
        "_session_store",
        "_outcome_tracker",
        "_lazarus",
        "_vibrana",
        "_atlas",
        "_temporal",
        "_sleep",
        "_wellnessai",
        "_predictive",
        "_voiceai",
        "_gamification",
        "_spaceweather",
        "_cgm",
    ]
    for slot in expected:
        assert hasattr(orch, slot), f"Missing slot: {slot}"
        assert getattr(orch, slot) is None, f"Slot {slot} should be None by default"


def test_configure_sets_all_subsystems():
    orch = SessionOrchestrator()
    mocks = {
        "evs": MagicMock(),
        "bio": MagicMock(),
        "entrainment": MagicMock(),
        "coordinator": MagicMock(),
        "recommender": MagicMock(),
        "device_manager": MagicMock(),
        "session_store": MagicMock(),
        "outcome_tracker": MagicMock(),
        "lazarus": MagicMock(),
        "vibrana": MagicMock(),
        "atlas": MagicMock(),
        "temporal": MagicMock(),
        "sleep": MagicMock(),
        "wellnessai": MagicMock(),
        "predictive": MagicMock(),
        "voiceai": MagicMock(),
        "gamification": MagicMock(),
        "spaceweather": MagicMock(),
        "cgm": MagicMock(),
    }
    orch.configure(**mocks)
    for key, mock in mocks.items():
        assert getattr(orch, f"_{key}") is mock, f"_{key} not set"
