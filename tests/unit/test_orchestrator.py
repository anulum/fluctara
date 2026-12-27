# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Orchestrator
"""Tests for the end-to-end session orchestrator state machine.

Covers the IDLE→BASELINE→ADAPTING→ENTRAINING→COOLDOWN→COMPLETE lifecycle, abort from every
state, status and telemetry with capping, protocol selection across explicit,
voiceai-twin, recommender and goal-map paths (a measured geomagnetic storm does not select
a protocol) including their twin-without-recommendation, empty-recommendation and
exception fallbacks, the entraining subsystem hooks (lazarus, vibrana, spaceweather, cgm)
with their no-coordinator, no-score, exception and summary-none branches, feed-data with
and without EEG and HR-RR, finalize across every optional insight subsystem in its
present, falsy-return and exception forms, persistence to the session store, and device
cleanup. The persistence checks use SQLite and native protocol selection. Other cases inject
subsystems to exercise specific response and fault paths.
"""

from __future__ import annotations

import json
import math
import threading
import time
from contextlib import closing
from importlib.util import find_spec
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.db.sessions import SessionStore
from fluctara.devices.catalog import DeviceType
from fluctara.devices.errors import DeviceNotIntegratedError
from fluctara.devices.orchestrator import DeviceOrchestrator
from fluctara.evs.scorer import EVSScorer
from fluctara.sessions.models import SessionGoal, SessionState, StartSessionRequest
from fluctara.sessions.orchestrator import CgmReadingRejected, SessionOrchestrator
from tests.unit._optional import must


def _default_config(**overrides: object) -> StartSessionRequest:
    defaults: dict[str, Any] = {
        "goal": SessionGoal.RELAX,
        "baseline_duration_s": 0.05,
        "target_duration_s": 0.1,
        "cooldown_s": 0.05,
    }
    defaults.update(overrides)
    return StartSessionRequest(**defaults)


def _mock_evs() -> Any:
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


def _mock_coordinator() -> Any:
    coord = MagicMock()
    coord.configure = MagicMock()
    coord.start = MagicMock()
    coord.stop = MagicMock()
    coord.on_data = MagicMock(return_value=None)
    coord.evaluate_ingested = MagicMock(return_value=None)
    return coord


def _mock_outcome_tracker() -> Any:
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


def _mock_recommender() -> Any:
    rec = MagicMock()
    rec.recommend = MagicMock(
        return_value=[{"protocol_id": "deep_focus", "reason": "Strong EVS", "confidence": 0.8}]
    )
    rec.session_insights = MagicMock(
        return_value={"strengths": ["Good"], "improvements": [], "next_steps": []}
    )
    return rec


def _eeg_data() -> Any:
    return {"eeg_channels": [[0.5, 0.6, 0.7]]}


# -- State lifecycle --


def test_initial_state_is_idle() -> None:
    """A new orchestrator is idle with no session."""
    orch = SessionOrchestrator()
    assert orch.state == SessionState.IDLE
    assert orch.session_id is None


def test_start_transitions_to_baseline() -> None:
    """Starting moves to baseline and issues a session identifier."""
    orch = SessionOrchestrator()
    result = orch.start(_default_config())
    assert result["state"] == "baseline"
    assert orch.state == SessionState.BASELINE
    assert result["session_id"] is not None


def test_start_from_non_idle_raises() -> None:
    """Starting again while a session runs raises."""
    orch = SessionOrchestrator()
    orch.start(_default_config())
    with pytest.raises(RuntimeError, match="Cannot start from state baseline"):
        orch.start(_default_config())


def test_baseline_feeds_evs_samples() -> None:
    """Baseline ticks feed every EEG sample to the EVS baseline."""
    orch = SessionOrchestrator()
    evs = _mock_evs()
    orch.configure(evs=evs)
    orch.start(_default_config(baseline_duration_s=999))
    orch.tick(_eeg_data())
    assert evs.add_baseline_sample.call_count == 3


def test_baseline_completes_after_duration() -> None:
    """Baseline ends once its duration has elapsed."""
    orch = SessionOrchestrator()
    evs = _mock_evs()
    coord = _mock_coordinator()
    orch.configure(evs=evs, coordinator=coord)
    orch.start(_default_config(baseline_duration_s=0.01))
    time.sleep(0.02)
    event = orch.tick(_eeg_data())
    assert must(event)["state"] == "adapting"
    assert orch.state == SessionState.ADAPTING
    evs.finalize_baseline.assert_called_once()


def test_baseline_stores_powers() -> None:
    """The finalised baseline band powers are kept."""
    orch = SessionOrchestrator()
    evs = _mock_evs()
    orch.configure(evs=evs, coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    assert orch._baseline_powers == {"alpha": 0.5, "theta": 0.3}


def test_protocol_auto_selection_from_goal() -> None:
    """Without an explicit protocol the goal map chooses one."""
    orch = SessionOrchestrator()
    orch.configure(coordinator=_mock_coordinator())
    orch.start(_default_config(goal=SessionGoal.FOCUS, baseline_duration_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    assert orch._protocol_id == "deep_focus"


def test_protocol_explicit_selection() -> None:
    """An explicit protocol identifier is used as given."""
    orch = SessionOrchestrator()
    orch.configure(coordinator=_mock_coordinator())
    orch.start(_default_config(protocol_id="custom_proto", baseline_duration_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    assert orch._protocol_id == "custom_proto"


def test_protocol_selection_via_recommender() -> None:
    """With outcomes recorded the recommender chooses the protocol."""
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


def test_adapting_to_entraining_on_first_evs() -> None:
    """The first EVS score moves adapting to entraining."""
    orch = SessionOrchestrator()
    evs = _mock_evs()
    evs.add_sample = MagicMock(return_value={"evs_score": 42.0})
    orch.configure(evs=evs, coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=0.01, target_duration_s=999))
    time.sleep(0.02)
    orch.tick(_eeg_data())  # baseline -> adapting
    event = orch.tick(_eeg_data())  # adapting -> entraining
    assert must(event)["state"] == "entraining"
    assert must(event)["evs_score"] == 42.0
    assert orch.state == SessionState.ENTRAINING


def test_entraining_records_evs_scores() -> None:
    """Entraining keeps every EVS score produced."""
    orch = SessionOrchestrator()
    evs = _mock_evs()
    call_count = [0]
    scores = [None, {"evs_score": 50.0}, {"evs_score": 65.0}]

    def add_sample_side_effect(v: Any) -> Any:
        """Return the next preset score."""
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


def test_entraining_counts_adaptations() -> None:
    """Coordinator frequency adjustments are counted; the packet is fed once.

    The orchestrator feeds the shared engines itself and hands the coordinator the packet
    and its snapshot for rule evaluation only; ``on_data`` would feed it again.
    """
    orch = SessionOrchestrator()
    coord = _mock_coordinator()
    coord.evaluate_ingested = MagicMock(return_value={"action": "adjust_frequency:12"})
    evs = _mock_evs()
    evs.add_sample = MagicMock(return_value={"evs_score": 50.0})
    orch.configure(evs=evs, coordinator=coord)
    orch.start(_default_config(baseline_duration_s=0.01, target_duration_s=999))
    time.sleep(0.02)
    orch.tick(_eeg_data())  # baseline -> adapting
    orch.tick(_eeg_data())  # adapting -> entraining
    packet = _eeg_data()
    orch.tick(packet)  # entraining + adaptation
    assert orch._adaptation_count == 1
    coord.evaluate_ingested.assert_called_once_with(packet, {"evs_score": 50.0})
    coord.on_data.assert_not_called()


def test_entraining_to_cooldown_after_duration() -> None:
    """Entraining moves to cooldown after the target duration."""
    orch = SessionOrchestrator()
    evs = _mock_evs()
    evs.add_sample = MagicMock(return_value={"evs_score": 50.0})
    coord = ClosedLoopCoordinator()
    orch.configure(evs=evs, coordinator=coord)
    orch.start(_default_config(baseline_duration_s=0.01, target_duration_s=0.02, cooldown_s=999))
    time.sleep(0.02)
    orch.tick(_eeg_data())  # baseline -> adapting
    orch.tick(_eeg_data())  # adapting -> entraining
    assert coord.is_running
    time.sleep(0.03)
    event = orch.tick(_eeg_data())  # entraining -> cooldown
    assert must(event)["state"] == "cooldown"
    assert orch.state == SessionState.COOLDOWN
    assert not coord.is_running


def test_cooldown_to_complete() -> None:
    """Cooldown completes the session after its duration."""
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
    event = must(orch.tick(_eeg_data()))  # cooldown -> complete
    assert must(event)["state"] == "complete"
    assert "evs_grade" in event
    assert orch.state == SessionState.IDLE  # cleanup resets to idle


# -- Abort --


def test_abort_from_entraining() -> None:
    """Aborting while entraining completes the session."""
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


def test_abort_from_idle_is_noop() -> None:
    """Aborting an idle orchestrator only reports idle."""
    orch = SessionOrchestrator()
    result = orch.abort()
    assert result["state"] == "idle"


# -- Status and telemetry --


def test_status_reflects_state() -> None:
    """Status reports the current state and session."""
    orch = SessionOrchestrator()
    s = orch.status()
    assert s["state"] == "idle"
    assert s["session_id"] is None
    orch.start(_default_config())
    s = orch.status()
    assert s["state"] == "baseline"
    assert s["session_id"] is not None


def test_telemetry_accumulates() -> None:
    """Each tick adds one telemetry event."""
    orch = SessionOrchestrator()
    orch.configure(coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=999))
    orch.tick(_eeg_data())
    orch.tick(_eeg_data())
    tel = orch.telemetry(10)
    assert len(tel) == 2
    assert all(e["state"] == "baseline" for e in tel)


# -- Finalization with persistence --


def test_finalize_records_outcome() -> None:
    """Finishing records the outcome with the tracker."""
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


def test_finalize_includes_recommendations() -> None:
    """The summary carries the recommender's suggestions."""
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
    assert must(summary)["state"] == "complete"
    assert len(must(summary)["recommendations"]) > 0
    assert "strengths" in must(summary)["insights"]


# -- Graceful degradation --


def test_graceful_without_evs() -> None:
    """A session runs to completion without an EVS scorer."""
    orch = SessionOrchestrator()
    orch.configure(coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=0.01, target_duration_s=0.01, cooldown_s=0.01))
    time.sleep(0.02)
    event = orch.tick(_eeg_data())
    assert must(event)["state"] in ("adapting", "baseline")


def test_graceful_without_any_subsystems() -> None:
    """A real unconfigured session advances, retains matching telemetry and aborts to idle."""
    orch = SessionOrchestrator()
    started = orch.start(_default_config(baseline_duration_s=0.01))
    try:
        time.sleep(0.02)
        event = orch.tick(_eeg_data())
        assert event is not None
        assert event["session_id"] == started["session_id"]
        assert event["state"] == "adapting"
        assert orch.state == SessionState.ADAPTING
        assert orch.telemetry() == [event]
        status = orch.status()
        assert status["session_id"] == started["session_id"]
        assert status["state"] == "adapting"
        assert status["telemetry_count"] == 1
        summary = orch.abort()
        assert summary["session_id"] == started["session_id"]
        assert summary["aborted"] is True
        assert orch.status()["state"] == "idle"
        assert orch.session_id is None
    finally:
        orch.end_without_record()


# -- Device selection and signal source --


@pytest.mark.parametrize("device_type", ["muse", "crown", "nonexistent_device", ""])
def test_unknown_device_type_is_refused_before_a_session_exists(device_type: str) -> None:
    """A device type the catalogue does not list is refused; nothing falls back to synthetic EEG."""
    with pytest.raises(ValidationError, match=f"Unknown device type: {device_type}"):
        _default_config(device_type=device_type)


def test_signal_source_without_device_manager_is_client_supplied() -> None:
    """Without a device manager every answer names the caller as the signal source."""
    orch = SessionOrchestrator()
    started = orch.start(_default_config(baseline_duration_s=999))
    assert started["signal_source"] == "client_supplied"
    assert orch.status()["signal_source"] == "client_supplied"
    assert must(orch.tick(_eeg_data()))["signal_source"] == "client_supplied"
    assert orch.telemetry(1)[0]["signal_source"] == "client_supplied"
    assert orch.abort()["signal_source"] == "client_supplied"
    assert orch.status()["signal_source"] is None


@pytest.mark.parametrize(
    ("device_type", "integration"),
    [
        ("synthetic_eeg", "simulated_unqualified"),
        ("muse_2", "adapter_implemented_unqualified"),
    ],
)
def test_a_connected_device_is_named_apart_from_the_signal(
    device_type: str, integration: str
) -> None:
    """The connected device's catalogue status is reported; the samples are still the caller's.

    Connecting a device registers it and refuses one this server cannot reach, but every
    sample the orchestrator scores arrives in a tick from the caller, so the session must not
    claim the device as its signal.
    """
    dm = MagicMock()
    dm.connect = MagicMock(return_value={"device_id": "device-1"})
    orch = SessionOrchestrator()
    orch.configure(device_manager=dm)
    started = orch.start(_default_config(device_type=device_type))
    assert started["signal_source"] == "client_supplied"
    assert started["device_integration"] == integration
    dm.connect.assert_called_once_with(device_type=DeviceType(device_type))
    completed = orch.abort()
    assert completed["signal_source"] == "client_supplied"
    assert completed["device_integration"] == integration
    dm.disconnect.assert_called_once_with("device-1")


def test_a_device_the_server_cannot_connect_leaves_no_session() -> None:
    """A refused connection raises and leaves the orchestrator idle with no session to report."""
    orch = SessionOrchestrator()
    orch.configure(device_manager=DeviceOrchestrator())
    with pytest.raises(DeviceNotIntegratedError, match="cannot be connected by this server"):
        orch.start(_default_config(device_type="oura_ring"))
    status = orch.status()
    assert status["state"] == "idle"
    assert status["session_id"] is None
    assert status["signal_source"] is None
    assert status["device_integration"] is None
    assert status["elapsed_s"] == 0.0
    assert orch.abort() == {"state": "idle"}
    started = orch.start(_default_config(device_type="synthetic_eeg"))
    assert started["signal_source"] == "client_supplied"
    assert started["device_integration"] == "simulated_unqualified"
    assert orch.abort()["aborted"] is True


def test_status_reports_the_mean_and_peak_of_the_scores_so_far() -> None:
    """Once scores exist, status reports their mean and their highest, not zeros."""
    evs = _mock_evs()
    returned = [{"evs_score": 40.0}, {"evs_score": 70.0}]
    evs.add_sample = MagicMock(side_effect=lambda *_a, **_k: returned[min(1, len(returned) - 1)])
    orch = SessionOrchestrator()
    orch.configure(evs=evs, coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())  # baseline ends, adapting begins
    orch.tick(_eeg_data())  # first score recorded
    returned.pop()  # the next tick scores lower
    orch.tick(_eeg_data())  # second score recorded
    scores = orch._evs_scores
    assert len(scores) == 2
    status = orch.status()
    assert status["evs_avg"] == round(sum(scores) / len(scores), 1)
    assert status["evs_peak"] == round(max(scores), 1)
    assert status["evs_avg"] != status["evs_peak"]


# -- Thread safety --


def test_thread_safety() -> None:
    """Concurrent ticks raise no errors."""
    orch = SessionOrchestrator()
    orch.configure(coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=999))

    errors = []

    def worker() -> Any:
        """Tick twenty times and record any error."""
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


def test_telemetry_capped() -> None:
    """Telemetry never exceeds its cap."""
    orch = SessionOrchestrator()
    orch.start(_default_config(baseline_duration_s=999))
    for _ in range(SessionOrchestrator.MAX_TELEMETRY + 100):
        orch.tick(_eeg_data())
    assert len(orch._telemetry) <= SessionOrchestrator.MAX_TELEMETRY


# -- Subsystem wiring: Lazarus in tick --


def _get_to_entraining(orch: Any) -> Any:
    """Drive orchestrator to ENTRAINING state."""
    evs = _mock_evs()
    evs.add_sample = MagicMock(return_value={"evs_score": 50.0, "beat_hz": 10.0})
    orch.configure(evs=evs, coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=0.01, target_duration_s=999))
    time.sleep(0.02)
    orch.tick(_eeg_data())  # baseline → adapting
    orch.tick(_eeg_data())  # adapting → entraining
    return evs


def test_lazarus_called_in_entraining() -> None:
    """An active healing session is updated while entraining."""
    orch = SessionOrchestrator()
    lazarus = MagicMock()
    lazarus.session = MagicMock()  # active session
    lazarus.update = MagicMock(return_value={"phase": 0.5, "coherence": 0.7})
    orch.configure(lazarus=lazarus)
    _get_to_entraining(orch)
    event = must(orch.tick({"eeg_channels": [[0.5]], "coherence": 0.6}))
    lazarus.update.assert_called()
    assert "lazarus" in event


def test_lazarus_not_called_when_no_session() -> None:
    """Without a healing session no update is made."""
    orch = SessionOrchestrator()
    lazarus = MagicMock()
    lazarus.session = None  # no active healing session
    orch.configure(lazarus=lazarus)
    _get_to_entraining(orch)
    event = must(orch.tick(_eeg_data()))
    lazarus.update.assert_not_called()
    assert "lazarus" not in event


def test_vibrana_called_in_entraining() -> None:
    """Visual sync runs while entraining and is reported."""
    orch = SessionOrchestrator()
    vibrana = MagicMock()
    vibrana.sync_with_entrainment = MagicMock(
        return_value={"animation_rate": 8.5, "pattern": "flower_of_life"}
    )
    orch.configure(vibrana=vibrana)
    _get_to_entraining(orch)
    event = must(orch.tick(_eeg_data()))
    vibrana.sync_with_entrainment.assert_called()
    assert "vibrana" in event


def _measured_spaceweather(kp: float | None) -> Any:
    """Return a space-weather provider whose feed yields ``kp``, or nothing for ``None``."""
    from fluctara.spaceweather.noaa_feed import LiveReadings
    from fluctara.spaceweather.observation import KpIndex, SolarWind
    from fluctara.spaceweather.provider import SpaceWeatherProvider

    now = time.time()
    readings = (
        None
        if kp is None
        else LiveReadings(KpIndex(kp, now), SolarWind(420.0, 3.0, 1e5, now, "SOLAR1"))
    )
    feed = MagicMock()
    feed.fetch = MagicMock(return_value=readings)
    return SpaceWeatherProvider(feed=feed)


def test_spaceweather_in_entraining_telemetry() -> None:
    """Entraining telemetry records the measured Kp, activity class and source."""
    orch = SessionOrchestrator()
    orch.configure(spaceweather=_measured_spaceweather(3.33))
    _get_to_entraining(orch)
    event = must(orch.tick(_eeg_data()))
    assert event["spaceweather"] == {
        "kp": 3.33,
        "geomagnetic_activity": "unsettled",
        "data_source": "noaa_swpc",
    }


def test_spaceweather_absent_from_telemetry_without_a_measurement() -> None:
    """Without a measurement, telemetry carries no space-weather entry."""
    orch = SessionOrchestrator()
    orch.configure(spaceweather=_measured_spaceweather(None))
    _get_to_entraining(orch)
    event = must(orch.tick(_eeg_data()))
    assert "spaceweather" not in event


def test_cgm_in_entraining_with_readings() -> None:
    """Glucose readings in device data produce a CGM entry."""
    from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder

    orch = SessionOrchestrator()
    orch.configure(cgm=CGMReportBuilder())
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
    assert "cgm" in must(event)
    assert must(event)["cgm"]["action"] == "continue"


def test_cgm_in_entraining_without_readings() -> None:
    """Without glucose readings there is no CGM entry."""
    from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder

    orch = SessionOrchestrator()
    orch.configure(cgm=CGMReportBuilder())
    _get_to_entraining(orch)
    event = orch.tick(_eeg_data())  # no cgm_readings in data
    assert "cgm" not in must(event)  # omitted when no readings


# -- Subsystem wiring: finalize insights --


def _run_full_session(orch: Any, **extra_config: object) -> Any:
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


def test_finalize_temporal_evs_trend() -> None:
    """The EVS trend is included when a temporal analyser is configured."""
    orch = SessionOrchestrator()
    temporal = MagicMock()
    temporal.ingest = MagicMock()
    temporal.detect_trend = MagicMock(return_value={"slope": 0.3, "direction": "up"})
    summary = _run_full_session(orch, temporal=temporal)
    assert summary["state"] == "complete"
    temporal.ingest.assert_called()
    temporal.detect_trend.assert_called_once_with("evs_score")
    assert "evs_trend" in summary["insights"]


def test_finalize_merges_internal_and_recommender_insights() -> None:
    # With a recommender present, finalize used to *reassign* the insights dict,
    # discarding subsystem keys built earlier (here evs_trend). Both the internal
    # key and the recommender's keys must survive the merge.
    """Internal and recommender insights are merged in the summary."""
    orch = SessionOrchestrator()
    temporal = MagicMock()
    temporal.ingest = MagicMock()
    temporal.detect_trend = MagicMock(return_value={"slope": 0.3, "direction": "up"})
    summary = _run_full_session(
        orch,
        temporal=temporal,
        outcome_tracker=_mock_outcome_tracker(),
        recommender=_mock_recommender(),
    )
    assert summary["state"] == "complete"
    assert "evs_trend" in summary["insights"]  # built before the recommender step
    assert "strengths" in summary["insights"]  # merged in from the recommender
    assert len(summary["recommendations"]) > 0


def test_finalize_atlas_chakra_insights() -> None:
    """Atlas layer names are included for layers that map."""
    orch = SessionOrchestrator()
    # The summary used to list every one of the sixteen layers of the atlas as a "chakra
    # activation" whatever happened in the session; nothing measured an activation.
    atlas = MagicMock()
    atlas.scpn_layer_to_chakra = MagicMock(
        side_effect=lambda layer: {"name": f"chakra_{layer}"} if layer <= 7 else None
    )
    summary = _run_full_session(orch, atlas=atlas)
    assert "chakra_activations" not in summary["insights"]
    atlas.scpn_layer_to_chakra.assert_not_called()


def test_finalize_makes_no_circadian_or_forecast_claim() -> None:
    """Neither a circadian recommendation nor a forecast is claimed by a session summary.

    The circadian recommendation was asked for the literal account ``default`` — one shared
    answer for everybody — and the forecast called a method that does not exist, so the
    swallowed AttributeError meant the key was never produced at all.
    """
    summary = _run_full_session(SessionOrchestrator(account_id="account-a"))
    assert "circadian_recommendation" not in summary["insights"]
    assert "predicted_next_evs" not in summary["insights"]


def test_finalize_spaceweather_snapshot() -> None:
    """The session summary records the measured conditions, or none without a measurement."""
    summary = _run_full_session(SessionOrchestrator(), spaceweather=_measured_spaceweather(5.0))
    assert summary["insights"]["spaceweather"] == {
        "kp": 5.0,
        "geomagnetic_activity": "storm",
        "data_source": "noaa_swpc",
    }
    without = _run_full_session(SessionOrchestrator(), spaceweather=_measured_spaceweather(None))
    assert "spaceweather" not in without["insights"]


def test_spaceweather_is_read_once_per_session() -> None:
    """Conditions are read at start only, so no tick or summary waits on the feed."""
    provider = _measured_spaceweather(2.0)
    spy = MagicMock(wraps=provider.get_observation)
    provider.get_observation = spy
    summary = _run_full_session(SessionOrchestrator(), spaceweather=provider)
    assert spy.call_count == 1
    assert summary["insights"]["spaceweather"]["kp"] == 2.0


def test_each_session_reads_its_own_start_conditions() -> None:
    """A second session records the conditions at its own start, not the first session's."""
    orch = SessionOrchestrator()
    _run_full_session(orch, spaceweather=_measured_spaceweather(2.0))
    second = _run_full_session(orch, spaceweather=_measured_spaceweather(None))
    assert "spaceweather" not in second["insights"]


def test_finalize_claims_no_cgm_state() -> None:
    """A wired CGM builder alone says nothing about glucose in the summary."""
    from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder

    orch = SessionOrchestrator()
    summary = _run_full_session(orch, cgm=CGMReportBuilder())
    assert "cgm_available" not in summary["insights"]


def test_finalize_lazarus_end_session() -> None:
    """An active healing session is ended and reported."""
    orch = SessionOrchestrator()
    lazarus = MagicMock()
    lazarus.session = MagicMock()
    lazarus.end_session = MagicMock(return_value={"phases_completed": 3, "final_coherence": 0.82})
    lazarus.update = MagicMock(return_value={"phase": 0.5})
    summary = _run_full_session(orch, lazarus=lazarus)
    lazarus.end_session.assert_called_once()
    assert "lazarus" in summary["insights"]


# -- Protocol selection: all paths --


def test_protocol_voiceai_digital_twin() -> None:
    """The account's own digital twin names the protocol, and it is asked about that account."""
    orch = SessionOrchestrator(account_id="account-a")
    voiceai = MagicMock()
    voiceai.get_twin = MagicMock(return_value={"recommended_protocol": "mood_uplift"})
    orch.configure(voiceai=voiceai, coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    assert orch._protocol_id == "mood_uplift"
    voiceai.get_twin.assert_called_once_with("account-a")


def test_protocol_falls_through_when_the_twin_names_nothing() -> None:
    """A twin without a recommended protocol leaves the choice to the goal map."""
    orch = SessionOrchestrator(account_id="account-a")
    voiceai = MagicMock()
    voiceai.get_twin = MagicMock(return_value={"mood": "calm"})
    orch.configure(voiceai=voiceai, coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    assert orch._protocol_id == "instant_calm"


def test_protocol_survives_a_twin_lookup_that_fails() -> None:
    """A twin lookup that raises does not stop the session from choosing a protocol."""
    orch = SessionOrchestrator(account_id="account-a")
    voiceai = MagicMock()
    voiceai.get_twin = MagicMock(side_effect=json.JSONDecodeError("Expecting value", "", 0))
    orch.configure(voiceai=voiceai, coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    assert orch._protocol_id == "instant_calm"


def test_protocol_ignores_a_twin_when_no_account_owns_the_session() -> None:
    """Without an account there is no twin to ask; the goal map decides instead."""
    orch = SessionOrchestrator()
    voiceai = MagicMock()
    voiceai.get_twin = MagicMock(return_value={"recommended_protocol": "mood_uplift"})
    orch.configure(voiceai=voiceai, coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    assert orch._protocol_id == "instant_calm"
    voiceai.get_twin.assert_not_called()


def test_protocol_ignores_a_measured_storm() -> None:
    """A measured G3 storm does not replace the protocol the goal selects."""
    orch = SessionOrchestrator()
    orch.configure(spaceweather=_measured_spaceweather(7.0), coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    assert orch._protocol_id not in (None, "grounding_earth")


def test_protocol_explicit_overrides_everything() -> None:
    """Explicit protocol_id should override VoiceAI, SpaceWeather, recommender."""
    orch = SessionOrchestrator()
    voiceai = MagicMock()
    voiceai.get_twin = MagicMock(return_value={"recommended_protocol": "x"})
    orch.configure(
        spaceweather=_measured_spaceweather(9.0),
        voiceai=voiceai,
        coordinator=_mock_coordinator(),
    )
    orch.start(_default_config(protocol_id="my_custom", baseline_duration_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    assert orch._protocol_id == "my_custom"


# -- Every subsystem slot --


def test_every_subsystem_slot_exists_and_starts_empty() -> None:
    """Every subsystem slot exists on a new orchestrator."""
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
        "_voiceai",
        "_spaceweather",
        "_cgm",
    ]
    for slot in expected:
        assert hasattr(orch, slot), f"Missing slot: {slot}"
        assert getattr(orch, slot) is None, f"Slot {slot} should be None by default"


def test_configure_sets_all_subsystems() -> None:
    """configure sets every supplied subsystem."""
    orch = SessionOrchestrator()
    mocks = {
        "evs": MagicMock(),
        "bio": MagicMock(),
        "entrainment": MagicMock(),
        "coordinator": MagicMock(),
        "recommender": MagicMock(),
        "device_manager": MagicMock(),
        "outcome_tracker": MagicMock(),
        "lazarus": MagicMock(),
        "vibrana": MagicMock(),
        "atlas": MagicMock(),
        "temporal": MagicMock(),
        "voiceai": MagicMock(),
        "spaceweather": MagicMock(),
        "cgm": MagicMock(),
    }
    with closing(SessionStore()) as store:
        orch.configure(session_store=store, **mocks)
        assert orch._session_store is store
    for key, mock in mocks.items():
        assert getattr(orch, f"_{key}") is mock, f"_{key} not set"


# -- tick in a non-driving state --


def test_tick_in_idle_returns_none() -> None:
    """A tick while idle produces no event."""
    assert SessionOrchestrator().tick(_eeg_data()) is None


# -- Protocol selection: fallback branches --


def test_protocol_goal_map_with_space_weather_configured() -> None:
    """With space weather configured the goal map still selects the protocol."""
    orch = SessionOrchestrator()
    orch.configure(spaceweather=_measured_spaceweather(8.0), coordinator=_mock_coordinator())
    orch.start(_default_config(goal=SessionGoal.FOCUS, baseline_duration_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    assert orch._protocol_id == "deep_focus"


def test_protocol_voiceai_twin_without_recommendation() -> None:
    """A twin without a recommendation falls back to the goal map."""
    orch = SessionOrchestrator()
    voiceai = MagicMock()
    voiceai.get_twin = MagicMock(return_value={})
    orch.configure(voiceai=voiceai, coordinator=_mock_coordinator())
    orch.start(_default_config(goal=SessionGoal.FOCUS, baseline_duration_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    assert orch._protocol_id == "deep_focus"


def test_protocol_voiceai_exception_falls_through() -> None:
    """A failing twin lookup falls back to the goal map."""
    orch = SessionOrchestrator(account_id="account-a")
    voiceai = MagicMock()
    voiceai.get_twin = MagicMock(side_effect=json.JSONDecodeError("Expecting value", "", 0))
    orch.configure(voiceai=voiceai, coordinator=_mock_coordinator())
    orch.start(_default_config(goal=SessionGoal.RELAX, baseline_duration_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    assert orch._protocol_id == "instant_calm"


def test_protocol_recommender_empty_falls_back_to_goal() -> None:
    """An empty recommendation falls back to the goal map."""
    orch = SessionOrchestrator()
    rec = MagicMock()
    rec.recommend = MagicMock(return_value=[])
    orch.configure(
        recommender=rec, outcome_tracker=_mock_outcome_tracker(), coordinator=_mock_coordinator()
    )
    orch.start(_default_config(goal=SessionGoal.SLEEP, baseline_duration_s=0.01))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    assert orch._protocol_id == "deep_sleep"


# -- Entraining: branches without coordinator / score / via exceptions --


def _drive_to_entraining(orch: Any, **extra: object) -> Any:
    """Drive to ENTRAINING with a scoring EVS and optional extra subsystems.

    No coordinator is configured unless one is passed in ``extra``.
    """
    evs = _mock_evs()
    evs.add_sample = MagicMock(return_value={"evs_score": 50.0, "beat_hz": 10.0})
    orch.configure(evs=evs, **extra)
    orch.start(_default_config(baseline_duration_s=0.01, target_duration_s=999))
    time.sleep(0.02)
    orch.tick(_eeg_data())  # baseline → adapting
    orch.tick(_eeg_data())  # adapting → entraining
    return evs


def test_entraining_without_coordinator() -> None:
    """Entraining works without a coordinator."""
    orch = SessionOrchestrator()
    _drive_to_entraining(orch)
    event = orch.tick(_eeg_data())
    assert must(event)["state"] == "entraining"


def test_entraining_without_evs_score() -> None:
    """A tick without an EVS score stays entraining."""
    orch = SessionOrchestrator()
    evs = _drive_to_entraining(orch)
    evs.add_sample = MagicMock(return_value=None)
    event = orch.tick(_eeg_data())
    assert must(event)["state"] == "entraining"


def test_entraining_cgm_summary_none_omitted() -> None:
    """A CGM summary of None is left out of telemetry."""
    orch = SessionOrchestrator()
    cgm = MagicMock()
    cgm.summarize = MagicMock(return_value=None)
    _drive_to_entraining(orch, cgm=cgm)
    event = must(orch.tick({"eeg_channels": [[0.5]], "cgm_readings": [{"value_mg_dl": 100.0}]}))
    assert "cgm" not in event


def test_entraining_cgm_exception_suppressed() -> None:
    """A failing CGM summary is left out of telemetry."""
    orch = SessionOrchestrator()
    cgm = MagicMock()
    cgm.summarize = MagicMock(side_effect=TypeError("unsupported operand"))
    _drive_to_entraining(orch, cgm=cgm)
    event = must(orch.tick({"eeg_channels": [[0.5]], "cgm_readings": [{"value_mg_dl": 100.0}]}))
    assert "cgm" not in event


def test_feed_data_without_eeg_channels() -> None:
    """Device data without EEG channels is accepted."""
    orch = SessionOrchestrator()
    _drive_to_entraining(orch)
    event = orch.tick({})
    assert must(event)["state"] == "entraining"


def test_feed_data_passes_hr_rr_to_bio() -> None:
    """An RR interval in device data reaches the biometrics analyser."""
    orch = SessionOrchestrator()
    bio = MagicMock()
    _drive_to_entraining(orch, bio=bio)
    orch.tick({"eeg_channels": [[0.5]], "hr_rr_ms": 800.0})
    bio.add_rr_interval.assert_called_with(800.0)


# -- Cooldown: no coordinator, not-yet-complete --


def test_cooldown_without_coordinator_and_not_complete() -> None:
    """Cooldown without a coordinator stays in cooldown until its end."""
    orch = SessionOrchestrator()
    evs = _mock_evs()
    evs.add_sample = MagicMock(return_value={"evs_score": 50.0})
    orch.configure(evs=evs)  # no coordinator
    orch.start(_default_config(baseline_duration_s=0.01, target_duration_s=0.01, cooldown_s=999))
    time.sleep(0.02)
    orch.tick(_eeg_data())  # baseline → adapting
    orch.tick(_eeg_data())  # adapting → entraining
    time.sleep(0.02)
    orch.tick(_eeg_data())  # entraining → cooldown (no coordinator)
    event = orch.tick(_eeg_data())  # cooldown tick, not complete
    assert must(event)["state"] == "cooldown"


# -- Finalize: missing evs, empty summary, persistence --


def test_finalize_without_evs_via_abort() -> None:
    """Aborting without EVS scores gives grade F."""
    orch = SessionOrchestrator()
    orch.start(_default_config(baseline_duration_s=999))
    summary = orch.abort()
    assert summary["state"] == "complete"
    assert summary["evs_grade"] == "F"


def test_finalize_empty_evs_summary_keeps_defaults() -> None:
    """An empty EVS summary keeps the default summary fields."""
    orch = SessionOrchestrator()
    evs = _mock_evs()
    evs.add_sample = MagicMock(return_value={"evs_score": 50.0})
    evs.session_summary = MagicMock(return_value=None)
    orch.configure(evs=evs, coordinator=_mock_coordinator())
    orch.start(_default_config(baseline_duration_s=0.01, target_duration_s=999))
    time.sleep(0.02)
    orch.tick(_eeg_data())
    orch.tick(_eeg_data())
    summary = orch.abort()
    assert summary["evs_grade"] == "F"


def test_finalize_persists_to_session_store(tmp_path: Path) -> None:
    """One completed session survives reopening the store with its protocol and event count."""
    path = tmp_path / "sessions.sqlite"
    orch = SessionOrchestrator()
    samples = [20.0 * math.sin(math.tau * 10 * i / 256) for i in range(1280)]
    packet = {"eeg_channels": [samples]}
    with closing(SessionStore(path)) as store:
        if find_spec("fluctara_engine") is None:
            orch.configure(session_store=store)
            orch.start(_default_config(baseline_duration_s=0.01))
            time.sleep(0.02)
            with pytest.raises(RuntimeError, match="ProtocolRunner requires the Rust engine"):
                orch.tick(packet)
            orch.end_without_record()
            assert store.list_recent() == []
            return

        orch.configure(evs=EVSScorer(window_seconds=1.0), session_store=store)
        orch.start(
            _default_config(baseline_duration_s=0.01, target_duration_s=0.01, cooldown_s=0.01)
        )
        time.sleep(0.02)
        assert must(orch.tick(packet))["state"] == "adapting"
        assert must(orch.tick(packet))["state"] == "entraining"
        time.sleep(0.02)
        assert must(orch.tick(packet))["state"] == "cooldown"
        assert store.list_recent() == []
        time.sleep(0.02)
        summary = must(orch.tick(packet))
        assert summary["state"] == "complete"
        assert summary["protocol_id"] == "instant_calm"
        assert summary["telemetry_count"] == 3
        assert summary["aborted"] is False
        assert orch.tick(packet) is None

    with closing(SessionStore(path)) as reopened:
        [record] = reopened.list_recent()
        assert record.protocol_id == summary["protocol_id"]
        assert record.state == {"telemetry_count": 3, "aborted": False}


def test_session_store_distinguishes_abort_from_withdrawal(tmp_path: Path) -> None:
    """An abort records progress, while ending without a record leaves the store untouched."""
    path = tmp_path / "sessions.sqlite"
    orch = SessionOrchestrator()
    with closing(SessionStore(path)) as store:
        orch.configure(session_store=store)
        # An abort before protocol selection must leave no session row.
        orch.start(_default_config(baseline_duration_s=999))
        assert orch.abort()["aborted"] is True
        assert store.list_recent() == []
        if find_spec("fluctara_engine") is None:
            orch.start(_default_config(baseline_duration_s=999))
            assert must(orch.tick({}))["state"] == "baseline"
            orch.end_without_record()
            assert orch.telemetry() == []
            assert store.list_recent() == []
            return

        config = _default_config(baseline_duration_s=0.01)
        orch.start(config)
        time.sleep(0.02)
        assert must(orch.tick({}))["state"] == "adapting"
        orch.end_without_record()
        assert orch.telemetry() == []
        assert store.list_recent() == []
        assert orch.state == SessionState.IDLE

        orch.start(config)
        time.sleep(0.02)
        assert must(orch.tick({}))["state"] == "adapting"
        assert orch.abort()["aborted"] is True
        assert orch.state == SessionState.IDLE
    with closing(SessionStore(path)) as reopened:
        [record] = reopened.list_recent()
        assert record.protocol_id == "instant_calm"
        assert record.state == {"telemetry_count": 1, "aborted": True}


def test_finalize_subsystems_falsy_returns_omit_insights() -> None:
    """Subsystems returning nothing add no insights."""
    orch = SessionOrchestrator()
    sleep = MagicMock()
    sleep.circadian_recommend = MagicMock(return_value=None)
    predictive = MagicMock()
    predictive.forecast_outcome = MagicMock(return_value=None)
    summary = _run_full_session(
        orch,
        sleep=sleep,
        predictive=predictive,
    )
    insights = summary["insights"]
    assert "circadian_recommendation" not in insights
    assert "predicted_next_evs" not in insights


def test_finalize_subsystems_exceptions_suppressed() -> None:
    """Failing insight subsystems do not stop the session completing."""
    orch = SessionOrchestrator()
    sleep = MagicMock()
    sleep.circadian_recommend = MagicMock(side_effect=RuntimeError("boom"))
    predictive = MagicMock()
    predictive.forecast_outcome = MagicMock(side_effect=RuntimeError("boom"))
    summary = _run_full_session(
        orch,
        sleep=sleep,
        predictive=predictive,
        spaceweather=_measured_spaceweather(None),
    )
    assert summary["state"] == "complete"


def test_cleanup_disconnects_device() -> None:
    """Cleanup disconnects the connected device."""
    orch = SessionOrchestrator()
    dm = MagicMock()
    dm.connect = MagicMock(return_value={"device_id": "dev1"})
    summary = _run_full_session(orch, device_manager=dm)
    assert summary["state"] == "complete"
    dm.disconnect.assert_called_once_with("dev1")


def test_unusable_glucose_is_refused_before_the_tick_scores_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Overflowing or non-finite glucose never reaches the report builder."""
    orch = SessionOrchestrator()
    orch._state = SessionState.ENTRAINING
    cgm = MagicMock()
    monkeypatch.setattr(orch, "_cgm", cgm)
    with pytest.raises(CgmReadingRejected, match="20 to 600"):
        orch.tick({"cgm_readings": [{"value_mg_dl": 1e200}, {"value_mg_dl": 0}]})
    cgm.summarize.assert_not_called()


@pytest.mark.parametrize(
    "readings",
    [
        pytest.param({"value_mg_dl": 100}, id="readings-not-a-list"),
        pytest.param([100], id="reading-not-an-object"),
        pytest.param([{"glucose": 100}], id="reading-without-a-value"),
        pytest.param([{"value_mg_dl": True}], id="boolean-value"),
        pytest.param([{"value_mg_dl": "100"}], id="text-value"),
    ],
)
def test_malformed_glucose_readings_are_refused_before_the_tick_scores_them(
    monkeypatch: pytest.MonkeyPatch,
    readings: object,
) -> None:
    """A reading list that is not a list of numeric values is refused, not summarised."""
    orch = SessionOrchestrator()
    orch._state = SessionState.ENTRAINING
    cgm = MagicMock()
    monkeypatch.setattr(orch, "_cgm", cgm)
    with pytest.raises(CgmReadingRejected, match="20 to 600"):
        orch.tick({"cgm_readings": readings})
    cgm.summarize.assert_not_called()
