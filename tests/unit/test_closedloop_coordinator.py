# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-loop coordinator
"""Drive the coordinator through its packet, frame, readout and session interfaces."""

from __future__ import annotations

import json
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from importlib.util import find_spec
from pathlib import Path
from typing import Any

import pytest

from fluctara.biometrics.processing import BiometricsAnalyzer, ClosedLoopController
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.frequency_controller import FrequencyController, FrequencyPlan
from fluctara.closedloop.state_metrics import RULE_METRICS, rule_metrics
from fluctara.closedloop.state_mirror import ClosedLoopStateMirror
from fluctara.closedloop.trust import TrustPolicy
from fluctara.contracts.frames import QualityAnnotation, QualitySeverity, SignalFrame
from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from fluctara.entrainment.runner import ProtocolRunner
from fluctara.evs.scorer import EVSScorer
from tests.device_python import device_path_without_engine, run_device_python
from tests.unit._optional import must
from tests.unit._rr_series import rhythm


def _wave(hz: float, count: int = 256) -> list[float]:
    """Sample a 20 µV sine wave at the coordinator's 256 Hz default rate."""
    return [20.0 * math.sin(math.tau * hz * n / 256) for n in range(count)]


def _with_intervals(rr: list[float]) -> BiometricsAnalyzer:
    """Load measured intervals through the production HRV buffer."""
    bio = BiometricsAnalyzer()
    for interval in rr:
        bio.add_rr_interval(interval)
    return bio


def _real_loop(
    bio: BiometricsAnalyzer | None = None, *, evs: EVSScorer | None = None, base: float = 10.0
) -> ClosedLoopCoordinator:
    """Start a run with independent rule cooldowns and the requested signal processors."""
    coordinator = ClosedLoopCoordinator(base_frequency=base)
    coordinator.configure(loop_engine=ClosedLoopController(), bio=bio, evs=evs)
    coordinator.start()
    return coordinator


def test_defaults() -> None:
    """An idle coordinator carries no commands or active processors."""
    session = ClosedLoopCoordinator()
    assert not session.is_running
    status = session.status()
    assert status["running"] is False
    assert status["adaptation_count"] == 0
    assert not any(status[key] for key in ("has_evs", "has_bio", "has_entrainment", "has_loop"))


def test_configure_attaches_engines() -> None:
    """All four production engines can be attached before the session starts."""
    session = ClosedLoopCoordinator()
    session.configure(
        evs=EVSScorer(),
        bio=BiometricsAnalyzer(),
        loop_engine=ClosedLoopController(),
        entrainment=ProtocolRunner(),
    )
    status = session.status()
    assert all(status[key] for key in ("has_evs", "has_bio", "has_entrainment", "has_loop"))


def test_start_stop() -> None:
    """A new start supersedes an earlier run and only its generation may stop it."""
    session = ClosedLoopCoordinator()
    previous = session.start()
    current = session.start()
    assert current > previous
    assert session.is_running
    assert not session.stop_run(previous)
    assert session.is_running
    assert session.stop_run(current)
    assert not session.is_running


def test_on_data_returns_none_when_stopped() -> None:
    """A stopped session ignores a complete EEG window."""
    session = ClosedLoopCoordinator()
    assert session.on_data({"eeg_channels": [_wave(6.0)]}) is None
    assert session.eeg_ring_stream_count == 0


def test_on_data_routes_to_evs() -> None:
    """A short packet counts immediately and a full second produces a score."""
    scorer = EVSScorer(window_seconds=1.0)
    session = _real_loop(evs=scorer)
    signal = _wave(10.0)
    assert session.on_data({"eeg_channels": [signal[:3]]}) is None
    assert scorer.samples_added == 3 and scorer.latest_snapshot() is None
    session.on_data({"eeg_channels": [signal[3:]]})
    assert scorer.samples_added == 256
    assert must(scorer.latest_snapshot())["evs_score"] > 0.0


def test_native_scorer_without_rate_metadata_scores_only_its_own_stream() -> None:
    """The direct engine can score its primary stream but cannot build sibling scorers."""
    from fluctara_engine import RustEVSScorer

    scorer = RustEVSScorer(window_seconds=1.0)
    session = ClosedLoopCoordinator()
    session.configure(evs=scorer)
    session.start()
    session.on_data({"eeg_channels": [_wave(10.0)]})
    assert scorer.snapshot_count == 1
    [stream] = session.evs_streams()
    assert stream["sample_rate"] is None and stream["samples_added"] is None
    session.on_data(_replay_frame())
    assert scorer.snapshot_count == 1
    assert session.evs_streams() == [stream]


def test_on_data_accepts_canonical_signal_frame() -> None:
    """The production scorer receives the three samples of an admitted frame once."""
    scorer = EVSScorer()
    session = _real_loop(evs=scorer)
    assert session.on_data(_replay_frame()) is None
    assert scorer.samples_added == 3
    [stream] = session.evs_streams()
    assert stream["stream"] == "stream:replay.stream"
    assert stream["samples_added"] == 3
    assert session.trust_receipts()[0]["reason"] == "contiguous"


def test_on_data_routes_to_biometrics() -> None:
    """One window and one heartbeat yield a theta profile and one retained interval."""
    bio = BiometricsAnalyzer()
    session = _real_loop(bio)
    event = must(session.on_data({"eeg_channels": [_wave(6.0)], "hr_rr_ms": 800.0}))
    [source] = event["eeg_combination"]["contributors"]
    assert source["rate_hz"] == 256.0
    assert source["profile"]["theta"] > 0.99
    assert bio.hrv_buffer_len() == 1
    assert event["metrics"]["stress"] is None and event["metrics"]["arousal"] is None


def test_adaptation_event_on_rule_trigger() -> None:
    """A complete theta window yields a scored adjustment and one command receipt."""
    session = _real_loop(BiometricsAnalyzer(), evs=EVSScorer(window_seconds=1.0))
    event = must(session.on_data({"eeg_channels": [_wave(6.0)]}))
    assert event["evs_score"] > 0
    assert event["action"] == "adjust_frequency:14.0"
    assert session.history() == [event]
    event["metrics"]["focus"] = -1.0
    event["outcomes"].clear()
    [saved] = session.history()
    assert saved["metrics"]["focus"] >= 0.0
    assert saved["outcomes"][0]["rule_name"] == "focus_low_smr"
    saved["outcomes"].clear()
    assert session.history()[0]["outcomes"][0]["adjustment"] == 4.0


def _record_runs(session: ClosedLoopCoordinator, count: int) -> list[dict[str, Any]]:
    """Record independent sessions, each with its own rule cooldown and starting beat."""
    events = []
    for index in range(count):
        session.configure(loop_engine=ClosedLoopController(), base_frequency=8.0 + index / 100)
        session.start()
        events.append(must(session.on_data({"rr_intervals_ms": [800.0, 900.0] * 16})))
        session.stop()
    return events


def test_history_accumulates() -> None:
    """Restarts and stops preserve command history in chronological order."""
    session = ClosedLoopCoordinator()
    events = _record_runs(session, 5)
    assert session.history(10) == events
    assert session.history(2) == events[-2:]
    assert session.history(0) == [] and session.history(-1) == []


def test_history_is_capped_to_recent_events() -> None:
    """After overflow the exact latest 200 adjustments remain available."""
    session = ClosedLoopCoordinator()
    events = _record_runs(session, session.MAX_HISTORY + 1)
    assert events[0]["action"] != events[1]["action"]
    assert session.history(len(events)) == events[1:]
    assert session.status()["adaptation_count"] == session.MAX_HISTORY


def test_hrv_metrics_are_passed_to_loop_engine() -> None:
    """A 42 ms RMSSD and a 72 bpm heart rate occupy the right rule inputs."""
    bio = _with_intervals([812.0, 854.0] * 15)
    session = _real_loop(bio)
    event = must(session.on_data({"hr_rr_ms": 812.0, "eeg_channels": [_wave(6.0)]}))
    assert bio.hrv_buffer_len() == 31
    assert tuple(event["metrics"]) == RULE_METRICS
    assert event["metrics"]["stress"] == pytest.approx(0.16)
    assert event["metrics"]["coherence"] is None
    assert event["metrics"]["focus"] < 0.01
    assert event["metrics"]["arousal"] == 0.5
    assert [r["rule_name"] for r in event["outcomes"]] == ["focus_low_smr"]


def test_biometrics_reads_full_channels_as_relative_powers_without_rr_interval() -> None:
    """Only the full channel contributes to focus, with delta through beta in the divisor."""
    bio = BiometricsAnalyzer()
    session = _real_loop(bio)
    full = [t + 0.5 * a for t, a in zip(_wave(6.0), _wave(10.0), strict=True)]
    event = must(session.on_data({"eeg_channels": [[0.1] * 4, full]}))
    [source] = event["eeg_combination"]["contributors"]
    assert source["channels"] == ["ch1"]
    powers = bio.eeg_band_powers(full, sample_rate=256.0)
    total = powers["delta"] + powers["theta"] + powers["alpha"] + powers["beta"]
    expected = (powers["alpha"] / total) / (powers["theta"] / total + 0.01)
    assert 0.2 < expected < 0.3
    assert event["metrics"]["focus"] == pytest.approx(expected)
    assert bio.hrv_buffer_len() == 0


def test_short_eeg_channels_skip_band_power_extraction() -> None:
    """A stressed heart could trigger a rule, but a partial EEG tick must wait."""
    session = _real_loop(_with_intervals([580.0, 582.0] * 15))
    assert session.on_data({"eeg_channels": [[0.1] * 4, [0.2] * 16]}) is None
    assert session.eeg_combination() is None and session.history() == []
    event = must(session.on_data({"eeg_channels": [[], _wave(10.0, 240)]}))
    assert event["outcomes"][0]["rule_name"] == "stress_high_reduce_freq"


def test_thread_safety() -> None:
    """Four concurrent packet writers must lose or duplicate no samples or heartbeats."""
    scorer, bio = EVSScorer(), BiometricsAnalyzer()
    session = _real_loop(bio, evs=scorer)
    ready = threading.Barrier(4)

    def worker() -> None:
        """Synchronise writers before submitting independent single-sample packets."""
        ready.wait(timeout=30)
        for _ in range(20):
            assert session.on_data({"eeg_channels": [[0.1]], "hr_rr_ms": 810.0}) is None

    with ThreadPoolExecutor(max_workers=4) as pool:
        writers = [pool.submit(worker) for _ in range(4)]
        for writer in writers:
            writer.result(timeout=60)
    assert scorer.samples_added == bio.hrv_buffer_len() == 80
    assert session.status()["eeg_session_s"] == pytest.approx(80 / 256, abs=0.001)
    assert session.eeg_combination() is None and session.history() == []


def test_status_reflects_state() -> None:
    """Public status reflects both lifecycle transitions."""
    session = ClosedLoopCoordinator()
    session.start()
    assert session.status()["running"] is True
    session.stop()
    assert session.status()["running"] is False


def test_rust_schema_outcome_adjusts_target_frequency() -> None:
    """The compiled stress rule supplies a delta, not an absolute target."""
    session = _real_loop(BiometricsAnalyzer())
    event = must(session.on_data({"rr_intervals_ms": [810.0, 812.0] * 10}))
    [outcome] = event["outcomes"]
    assert outcome["param_index"] == 0 and outcome["adjustment"] == -2.0
    assert event["action"] == "adjust_frequency:8.0"
    assert session.status()["target_frequency"] == 8.0
    assert session.status()["frequency_adjustment_count"] == 1


def test_frequency_clamped_to_band() -> None:
    """The planned action and applied target agree at the lower bound."""
    session = _real_loop(BiometricsAnalyzer(), base=1.0)
    event = must(session.on_data({"rr_intervals_ms": [810.0, 812.0] * 10}))
    assert event["action"] == f"adjust_frequency:{session.MIN_HZ}"
    assert session.status()["target_frequency"] == session.MIN_HZ


def test_highest_confidence_frequency_outcome_wins() -> None:
    """Low focus outweighs both competing cardiac rules, irrespective of rule order."""
    session = _real_loop(_with_intervals([580.0, 582.0] * 15))
    event = must(session.on_data({"eeg_channels": [_wave(6.0)]}))
    stress, focus, arousal = event["outcomes"]
    assert stress["confidence"] < focus["confidence"] > arousal["confidence"]
    assert focus["rule_name"] == "focus_low_smr"
    assert event["action"] == "adjust_frequency:14.0"
    assert session.status()["target_frequency"] == 14.0
    assert session.status()["frequency_adjustment_count"] == 1


def test_non_frequency_param_index_yields_no_action() -> None:
    """An amplitude rule or an incomplete frequency rule cannot move the beat."""
    controller = FrequencyController()
    plan = controller.plan_outcomes(
        [
            {"param_index": 1, "adjustment": 2.0, "confidence": 1.0},
            {"param_index": 0, "confidence": 1.0},
        ]
    )
    assert plan == FrequencyPlan("no_action", None, 10.0, 0)
    assert not controller.apply_plan(plan)
    assert controller.history == []


def test_switch_protocol_outcome_is_reported() -> None:
    """The first named action takes precedence without consuming an adjustment."""
    controller = FrequencyController()
    [stress] = ClosedLoopController().evaluate_rules([0.95, 0.8, 0.9, 0.5], 0.0)
    switch = {"action": "switch_protocol", "protocol_id": "sleep-reset"}
    legacy = {"action": "adjust_frequency", "value": 12}
    plan = controller.plan_outcomes([stress, switch, legacy])
    assert plan == FrequencyPlan("switch_protocol:sleep-reset", None, 10.0, 0)
    assert not controller.apply_plan(plan)
    named = controller.plan_outcomes([legacy, switch])
    assert named == FrequencyPlan("adjust_frequency:12", None, 10.0, 0)
    assert not controller.apply_plan(named)
    adjustment = controller.plan_outcomes([stress])
    assert adjustment == FrequencyPlan("adjust_frequency:8.0", -2.0, 8.0, 1)
    assert controller.current_beat_hz == 10.0 and controller.history == []
    assert controller.apply_plan(adjustment)
    assert controller.current_beat_hz == 8.0 and len(controller.history) == 1


def test_equal_confidence_preserves_rule_order_and_full_precision() -> None:
    """Add the first tied adjustment to the original beat before rounding the receipt."""
    controller = FrequencyController(base_beat_hz=10.0004)
    first = {"param_index": 0, "adjustment": 0.0004, "confidence": 0.9}
    second = {"param_index": 0, "adjustment": -1.0, "confidence": 0.9}
    plan = controller.plan_outcomes([first, second])
    assert plan == FrequencyPlan("adjust_frequency:10.001", 0.0004, 10.001, 1)
    assert controller.history == []
    assert controller.apply_plan(plan)
    assert round(controller.current_beat_hz, 3) == plan.target_hz


def test_preview_counts_zero_deltas_and_stops_at_the_history_limit() -> None:
    """A zero delta needs no retune, even as the bounded history rolls over."""
    controller = FrequencyController()
    for count in range(1, controller.MAX_HISTORY + 2):
        plan = controller.plan_outcomes([{"param_index": 0, "adjustment": 0.0}])
        assert plan.adjustment_count == min(200, count)
        assert not controller.apply_plan(plan)
        assert len(controller.history) == plan.adjustment_count
    assert controller.current_beat_hz == 10.0
    assert controller.history[-1].delta_hz == 0.0


def test_mirrored_rule_commits_the_same_beat_and_count_for_both_workers(tmp_path: Path) -> None:
    """A scored command reaches the other worker with an independent EEG receipt."""
    path = tmp_path / "coordinator.db"
    with (
        closing(ClosedLoopStateMirror(path)) as here,
        closing(ClosedLoopStateMirror(path)) as there,
    ):
        live, reader = ClosedLoopCoordinator(), ClosedLoopCoordinator()
        live.attach_state_mirror(here, "listener")
        reader.attach_state_mirror(there, "listener")
        scorer = EVSScorer(window_seconds=1.0)
        live.configure(evs=scorer, bio=BiometricsAnalyzer(), loop_engine=ClosedLoopController())
        live.start()
        event = must(live.on_data({"eeg_channels": [_wave(6.0)]}))
        assert event["action"] == "adjust_frequency:14.0"
        assert event["command_generation"] > 0
        assert reader.status()["target_frequency"] == scorer.target_hz == 14.0
        assert reader.status()["frequency_adjustment_count"] == 1
        event["eeg_combination"]["contributors"].clear()
        [remote] = reader.history()
        assert remote["eeg_combination"]["contributors"][0]["channels"] == ["ch0"]
        remote["eeg_combination"]["contributors"].clear()
        assert live.history()[0]["eeg_combination"] == live.eeg_combination()
        live.stop()
        assert not reader.status()["running"]
        assert reader.history()[0]["action"] == "adjust_frequency:14.0"


def test_start_resets_target_to_base() -> None:
    """A new run starts at its base, clears adjustments and retains prior receipts."""
    scorer = EVSScorer(window_seconds=1.0)
    session = _real_loop(BiometricsAnalyzer(), evs=scorer)
    event = must(session.on_data({"eeg_channels": [_wave(6.0)]}))
    assert session.status()["target_frequency"] == scorer.target_hz == 14.0
    assert session.status()["frequency_adjustment_count"] == 1
    session.stop()
    session.start()
    assert session.status()["target_frequency"] == scorer.target_hz == 10.0
    assert session.status()["frequency_adjustment_count"] == scorer.samples_added == 0
    assert session.history() == [event]


def test_configure_sets_base_frequency() -> None:
    """The configured base governs the next session."""
    session = ClosedLoopCoordinator()
    session.configure(base_frequency=6.0)
    session.start()
    assert session.status()["target_frequency"] == 6.0


def test_start_points_the_scorer_at_the_base_frequency() -> None:
    """Start targets the scorer before the first sample arrives."""
    scorer = EVSScorer()
    assert scorer.target_hz is None
    session = _real_loop(evs=scorer, base=6.0)
    assert session.status()["target_frequency"] == scorer.target_hz == 6.0


def test_frequency_changes_move_the_scorer_target_only_when_the_beat_changes() -> None:
    """Retuning clears scores, whereas a clamped adjustment preserves the full window."""
    for base in (10.0, ClosedLoopCoordinator.MAX_HZ):
        scorer = EVSScorer(window_seconds=1.0)
        session = _real_loop(BiometricsAnalyzer(), evs=scorer, base=base)
        event = must(session.on_data({"eeg_channels": [_wave(6.0)]}))
        assert event["outcomes"][0]["adjustment"] == 4.0
        assert scorer.target_hz == session.status()["target_frequency"] == min(base + 4.0, 40.0)
        if base == 10.0:
            assert scorer.latest_snapshot() is None and scorer.snapshot_count == 0
        else:
            assert scorer.snapshot_count == 1
            assert must(scorer.latest_snapshot())["evs_score"] == event["evs_score"]


def test_evaluate_ingested_never_feeds_the_engines() -> None:
    """Evaluation uses the caller's real snapshot and leaves both input counts unchanged."""
    scorer, bio = EVSScorer(window_seconds=1.0), BiometricsAnalyzer()
    session = _real_loop(bio, evs=scorer)
    samples = _wave(6.0, 300)
    scorer.add_samples(samples)
    snapshot = must(scorer.latest_snapshot())
    bio.add_rr_interval(800.0)
    event = must(
        session.evaluate_ingested({"eeg_channels": [samples], "hr_rr_ms": 800.0}, dict(snapshot))
    )
    assert event["evs_score"] == snapshot["evs_score"]
    assert scorer.samples_added == 300 and bio.hrv_buffer_len() == 1


def test_on_data_feeds_each_sample_once() -> None:
    """The direct ingestion path counts both EEG samples and the sole heartbeat."""
    scorer, bio = EVSScorer(), BiometricsAnalyzer()
    session = _real_loop(bio, evs=scorer)
    assert session.on_data({"eeg_channels": [[0.1, 0.2]], "hr_rr_ms": 800.0}) is None
    assert scorer.samples_added == 2 and bio.hrv_buffer_len() == 1


def test_evaluate_ingested_is_inert_until_started() -> None:
    """An idle coordinator cannot command or keep a pending EEG window."""
    session = ClosedLoopCoordinator()
    assert session.evaluate_ingested({"eeg_channels": [[0.1]]}, None) is None
    assert session.eeg_ring_stream_count == 0


def test_small_packets_fill_a_window_before_bands_are_computed() -> None:
    """After ten packets the FFT sees exactly the trailing second, excluding older samples."""
    bio = BiometricsAnalyzer()
    session = _real_loop(bio)
    samples = [90.0, -90.0, 90.0, -90.0] + _wave(6.0)
    for start in range(0, 234, 26):
        chunk = samples[start : start + 26]
        assert session.evaluate_ingested({"eeg_channels": [chunk]}, None) is None
        assert session.eeg_combination() is None
    event = must(session.evaluate_ingested({"eeg_channels": [samples[234:]]}, None))
    [source] = event["eeg_combination"]["contributors"]
    assert source["window_end_s"] == pytest.approx(260 / 256, abs=0.001)
    assert source["profile"]["theta"] > 0.9999
    assert source["profile"]["beta"] == 0.0


def test_start_discards_the_previous_sessions_samples() -> None:
    """A new run needs all 256 of its own samples, even after an unfinished window."""
    session = _real_loop(BiometricsAnalyzer())
    session.evaluate_ingested({"eeg_channels": [_wave(10.0, 200)]}, None)
    session.start()
    samples = _wave(6.0)
    assert session.evaluate_ingested({"eeg_channels": [samples[:100]]}, None) is None
    assert session.eeg_combination() is None
    event = must(session.evaluate_ingested({"eeg_channels": [samples[100:]]}, None))
    assert event["eeg_combination"]["combined"]["theta"] > 0.99


def test_identified_electrodes_retain_separate_regional_profiles() -> None:
    """Fixed sites and channel labels both contribute without inventing unknown channels."""
    session = _real_loop(BiometricsAnalyzer())
    frame = SignalFrameFactory(
        stream_id="cap.eeg",
        source_id="cap",
        source_kind="replay.edf",
        channels=[
            SignalChannel("eeg.0", "eeg.potential", "uV", body_site="O1"),
            SignalChannel("eeg.Cz", "eeg.potential", "uV"),
        ],
        sample_rate_hz=256,
        epoch_id="first",
        simulated=True,
        uncertainty_ns=0,
    ).build([_wave(10.0), _wave(6.0)], ticks=0, sequence=1)
    assert session.on_data(frame) is None
    regions = must(session.eeg_combination())["regions"]
    assert set(regions) == {"occipital", "central"}
    assert regions["occipital"]["profile"]["alpha"] > 0.99
    assert regions["central"]["profile"]["theta"] > 0.99
    regions["central"]["profile"].clear()
    assert must(session.eeg_combination())["regions"]["central"]["profile"]["theta"] > 0.99


def test_a_channel_that_has_not_filled_its_window_is_passed_over() -> None:
    """The two full channels get equal weight and the empty channel gets none."""
    session = _real_loop(BiometricsAnalyzer())
    session.evaluate_ingested({"eeg_channels": [[], _wave(6.0), _wave(10.0)]}, None)
    [source] = must(session.eeg_combination())["contributors"]
    assert source["channels"] == ["ch1", "ch2"]
    assert source["profile"]["theta"] == pytest.approx(0.5, abs=0.001)
    assert source["profile"]["alpha"] == pytest.approx(0.5, abs=0.001)


def _replay_frame(*, sequence: int = 1, ticks: int = 0) -> SignalFrame:
    """Build one canonical replay frame the acquisition monitor will accept."""
    return SignalFrameFactory(
        stream_id="replay.stream",
        source_id="replay.source",
        source_kind="replay.fixture",
        channels=[SignalChannel("eeg", "eeg.potential", "uV")],
        sample_rate_hz=256,
        epoch_id="replay-epoch",
        simulated=True,
        uncertainty_ns=0,
    ).build([[0.1, 0.2, 0.3]], ticks=ticks, sequence=sequence)


def test_an_untrusted_frame_drives_no_command_and_is_receipted_separately() -> None:
    """A frame the producer marks unusable must reach neither the engines nor history."""
    scorer = EVSScorer()
    bio = _with_intervals([580.0, 582.0] * 15)
    coordinator = _real_loop(bio, evs=scorer)

    frame = _replay_frame()
    frame.quality.append(
        QualityAnnotation(channel_index=0, code="artefact", severity=QualitySeverity.INVALID)
    )
    result = coordinator.on_data(frame)

    assert result is None
    assert scorer.samples_added == 0 and coordinator.eeg_ring_stream_count == 0
    assert coordinator.status()["frequency_adjustment_count"] == 0
    # Command history stays empty; the refusal lives in its own receipt store.
    assert coordinator.history() == []
    receipts = coordinator.trust_receipts()
    assert len(receipts) == 1
    assert receipts[0]["admission"] == "hold"
    assert receipts[0]["reason"] == "untrusted:invalid_quality"
    assert receipts[0]["state"] == "invalid_quality"
    status = coordinator.status()
    assert status["control_admission_off"] is False
    assert status["trust_receipt_count"] == 1


def test_a_persistently_untrusted_stream_latches_the_coordinator_off() -> None:
    """Escalation reaches the coordinator's own status, not only the gate."""
    coordinator = ClosedLoopCoordinator()
    coordinator.start()

    # Four sequence gaps in a row exceed the default tolerance of three.
    for index, sequence in enumerate((3, 6, 9, 12, 15), start=1):
        assert coordinator.on_data(_replay_frame(sequence=sequence, ticks=index * 100)) is None

    assert coordinator.status()["control_admission_off"] is True
    assert coordinator.trust_receipts()[-1]["admission"] == "off"
    # A clean frame is still refused while latched.
    assert coordinator.on_data(_replay_frame(sequence=99, ticks=9_000)) is None
    assert coordinator.trust_receipts()[-1]["reason"] == "latched_off"


def test_starting_a_session_clears_a_latched_refusal_and_its_receipts() -> None:
    """Only a deliberate session start re-establishes trust."""
    coordinator = ClosedLoopCoordinator()
    coordinator.start()
    for index, sequence in enumerate((3, 6, 9, 12, 15), start=1):
        coordinator.on_data(_replay_frame(sequence=sequence, ticks=index * 100))
    assert coordinator.status()["control_admission_off"] is True

    coordinator.start()

    assert coordinator.status()["control_admission_off"] is False
    assert coordinator.trust_receipts() == []


def test_a_sensor_paired_again_is_shown_without_a_session_and_held_in_one() -> None:
    """Pairing a strap takes longer than the staleness bound. Only a session latches on it."""
    idle, running = ClosedLoopCoordinator(), ClosedLoopCoordinator()
    running.start()
    for coordinator in (idle, running):
        assert _pair_and_send(coordinator, "epoch-a") == ["contiguous"] * 3
        coordinator.unplug_sensor_stream("ble.hr")

    time.sleep(TrustPolicy().max_stale_ns / 1e9 + 0.1)

    assert _pair_and_send(idle, "epoch-b") == [
        "untrusted:new_epoch",
        "contiguous",
        "contiguous",
    ]
    assert idle.status()["control_admission_off"] is False
    assert _pair_and_send(running, "epoch-b") == [
        "stale_beyond_bound",
        "latched_off",
        "latched_off",
    ]
    assert running.status()["control_admission_off"] is True


def _pair_and_send(coordinator: ClosedLoopCoordinator, epoch: str) -> list[str]:
    """Send three frames of a newly paired strap and return the reason of each admission."""
    strap = SignalFrameFactory(
        stream_id="ble.hr",
        source_id="strap-1",
        source_kind="wearable.ble",
        channels=[SignalChannel("rr", "cardiac.rr_interval", "ms")],
        sample_rate_hz=1,
        epoch_id=epoch,
        simulated=True,
    )
    return [
        coordinator.ingest_sensor_frame(
            strap.build([[810.0, 825.0]], ticks=number * 1_000_000_000, sequence=number)
        )["reason"]
        for number in range(1, 4)
    ]


def test_trust_receipts_are_capped_like_the_command_history() -> None:
    """A long-running refusal must not grow the receipt store without bound."""
    coordinator = ClosedLoopCoordinator()
    coordinator.start()

    over_cap = ClosedLoopCoordinator.MAX_HISTORY + 5
    for index in range(over_cap):
        # Every frame skips a stream position, so every one is receipted.
        coordinator.on_data(_replay_frame(sequence=index * 3 + 3, ticks=(index + 1) * 100))

    assert coordinator.status()["trust_receipt_count"] == ClosedLoopCoordinator.MAX_HISTORY
    assert len(coordinator.trust_receipts(n=over_cap)) == ClosedLoopCoordinator.MAX_HISTORY


class TestProductionRulesReadTheRightMetrics:
    """The engine reads stress, coherence, focus and arousal in this order."""

    def test_missing_inputs_fire_no_rule(self) -> None:
        """Missing metrics must fail all four thresholds."""
        assert _real_loop().evaluate_ingested({}, None) is None

    def test_a_high_evs_score_is_not_read_as_stress(self) -> None:
        """An entrained signal and relaxed heart should leave the beat alone."""
        scorer = EVSScorer(window_seconds=1.0)
        relaxed = _with_intervals([950.0, 1050.0] * 15)
        session = _real_loop(relaxed, evs=scorer)
        scorer.add_samples(_wave(10.0))
        snapshot = must(scorer.latest_snapshot())
        assert snapshot["evs_score"] > 0.7
        assert session.evaluate_ingested({}, dict(snapshot)) is None
        assert session.history() == []

    def test_a_stressed_heart_fires_the_stress_rule(self) -> None:
        """Very short, regular beats trigger both cardiac rules and no EEG rule."""
        stressed = _with_intervals([580.0, 582.0] * 15)
        event = must(_real_loop(stressed).evaluate_ingested({}, None))
        assert event["metrics"] == {
            "stress": pytest.approx(0.96),
            "coherence": None,
            "focus": None,
            "arousal": 0.9,
        }
        fired = {outcome["rule_name"] for outcome in event["outcomes"]}
        assert fired == {"stress_high_reduce_freq", "arousal_high_alpha"}
        json.dumps(event, allow_nan=False)

    def test_coherence_comes_from_the_streamed_rr_window(self) -> None:
        """Resonance keeps the coherence rule quiet while alternating beats trigger it once."""
        resonant = _real_loop(BiometricsAnalyzer())
        for rr in rhythm(60):
            assert resonant.evaluate_ingested({"hr_rr_ms": rr}, None) is None
        event = must(resonant.on_data({"eeg_channels": [_wave(6.0)]}))
        assert event["metrics"]["coherence"] > 0.6
        assert [row["rule_name"] for row in event["outcomes"]] == ["focus_low_smr"]

        irregular = _real_loop()
        events = [irregular.evaluate_ingested({"hr_rr_ms": rr}, None) for rr in [900.0, 800.0] * 30]
        [fired] = [result for result in events if result is not None]
        assert fired["outcomes"][0]["rule_name"] == "coherence_low_schumann"
        assert fired["metrics"]["coherence"] < 0.4
        assert fired["action"] == "adjust_frequency:7.83"

    def test_start_clears_the_rr_window(self) -> None:
        """A tick just after restart has no coherence from the previous run."""
        session = _real_loop(BiometricsAnalyzer())
        session.evaluate_ingested({"rr_intervals_ms": rhythm(60)}, None)
        session.start()
        event = must(session.on_data({"eeg_channels": [_wave(6.0)]}))
        assert event["metrics"]["coherence"] is None

    def test_unusable_inputs_are_unavailable(self) -> None:
        """A string interval, an infinite RMSSD and a Boolean heart rate are not readings."""
        session = _real_loop()
        assert session.evaluate_ingested({"hr_rr_ms": "810"}, None) is None
        metrics = rule_metrics(
            {"rmssd_ms": math.inf, "mean_hr_bpm": True}, coherence=None, focus=None
        )
        assert metrics == {"stress": None, "coherence": None, "focus": None, "arousal": None}


def test_latched_off_holds_legacy_mapping_and_evaluate_ingested_commands() -> None:
    """The lockout holds both ingestion paths until a deliberate new start."""
    session = ClosedLoopCoordinator()
    session.start()
    assert session.on_data({"rr_intervals_ms": [800.0, 820.0]}) is None
    for index, sequence in enumerate((3, 6, 9, 12, 15), start=1):
        assert session.on_data(_replay_frame(sequence=sequence, ticks=index * 100)) is None
    assert session.status()["control_admission_off"] is True

    scorer, bio = EVSScorer(window_seconds=1.0), BiometricsAnalyzer()
    session.configure(evs=scorer, bio=bio, loop_engine=ClosedLoopController())
    receipts_before = len(session.trust_receipts())
    packet = {"eeg_channels": [_wave(6.0)], "hr_rr_ms": 820.0}
    assert session.on_data(packet) is None
    assert session.evaluate_ingested(packet, None) is None
    assert scorer.samples_added == bio.hrv_buffer_len() == 0
    assert session.history() == [] and session.eeg_combination() is None
    assert len(session.trust_receipts()) == receipts_before + 2
    assert [r["reason"] for r in session.trust_receipts(2)] == ["latched_off"] * 2
    session.start()
    event = must(session.on_data(packet))
    assert event["action"] == "adjust_frequency:14.0"
    assert scorer.samples_added == 256 and bio.hrv_buffer_len() == 1


def test_coordinator_sensor_bus_routes_ibi_frame_and_kuramoto_observations() -> None:
    """Ingest all admitted beats and withhold the one from the disconnected strap."""
    session = ClosedLoopCoordinator()
    scorer, bio = EVSScorer(), BiometricsAnalyzer()
    session.configure(evs=scorer, bio=bio)
    _exercise_strap(session)
    assert scorer.samples_added == 0
    assert bio.hrv_buffer_len() == 3
    session.configure(loop_engine=ClosedLoopController())
    event = must(session.on_data({"rr_intervals_ms": [800.0] * 7}))
    # The first three beats were 810, 825 and 820 ms. The rejected 830 must leave no trace.
    rmssd = math.sqrt((15.0**2 + 5.0**2 + 20.0**2) / 9)
    assert event["metrics"]["stress"] == pytest.approx(1.0 - rmssd / 50.0)
    assert event["metrics"]["arousal"] == 0.5
    assert bio.hrv_buffer_len() == 10


def test_strap_admission_and_unplug_without_the_native_engine(tmp_path: Path) -> None:
    """A Python installation still projects admitted frames and withdraws bad observations."""
    run_device_python(__file__, pythonpath=device_path_without_engine(tmp_path))


def _exercise_strap(session: ClosedLoopCoordinator) -> None:
    """Route a burst, lose contact, recover and unplug on the installed projector."""
    from fluctara.devices.sensor_projector import ChannelProjectionConfig
    from fluctara.scpn.bridge import CompiledKuramotoBridge
    from fluctara.scpn.kuramoto_compiler import KuramotoProtocolCompiler

    kuramoto = CompiledKuramotoBridge(KuramotoProtocolCompiler.compile(seed=11))
    session.attach_kuramoto(kuramoto)
    session.configure_sensor_channel(
        "ble.hr",
        0,
        ChannelProjectionConfig(mode="auto", transport_latency_s=0.010, kuramoto_obs_idx=0),
    )
    session.start()
    strap = SignalFrameFactory(
        stream_id="ble.hr",
        source_id="strap-1",
        source_kind="wearable.ble",
        channels=[SignalChannel("rr", "cardiac.rr_interval", "ms")],
        sample_rate_hz=1,
        epoch_id="ep-ble",
        simulated=True,
        uncertainty_ns=1_000_000,
    )
    session.on_data(strap.build([[810.0, 825.0]], ticks=1_000_000_000, sequence=1))
    assert kuramoto.snapshot()["active_observations"] == 1
    status = session.status()
    assert status["active_sensor_streams"] == 1
    assert status["has_kuramoto"] is True
    assert session.sensor_bus_summary()["active_stream_count"] == 1

    bad_frame = strap.build(
        [[830.0]],
        ticks=2_000_000_000,
        sequence=2,
        quality=[QualityAnnotation(code="lead_off", severity=QualitySeverity.INVALID)],
    )
    assert session.on_data(bad_frame) is None
    assert kuramoto.snapshot()["active_observations"] == 0
    session.on_data(strap.build([[820.0]], ticks=3_000_000_000, sequence=3))
    assert kuramoto.snapshot()["active_observations"] == 1
    assert [r["admission"] for r in session.trust_receipts()] == ["admit", "hold", "admit"]
    detached = session.unplug_sensor_stream("ble.hr")
    assert detached[0][0] == 0
    assert kuramoto.snapshot()["active_observations"] == 0
    assert session.status()["active_sensor_streams"] == 0


def test_event_and_readouts_leave_the_recorded_eeg_intact() -> None:
    """Readers can annotate a result without changing another reader's channel provenance."""
    session = ClosedLoopCoordinator()
    session.configure(bio=BiometricsAnalyzer(), loop_engine=ClosedLoopController())
    session.start()
    event = must(session.on_data({"eeg_channels": [_wave(6.0)]}))
    recorded = must(session.eeg_combination())
    assert recorded["contributors"][0]["channels"] == ["ch0"]
    event["eeg_combination"]["contributors"][0]["channels"].clear()
    assert recorded == session.history()[0]["eeg_combination"] == session.eeg_combination()
    recorded["combined"]["theta"] = -1.0
    assert must(session.eeg_combination())["combined"]["theta"] > 0.99


def test_status_does_not_expose_the_membership_log() -> None:
    """Each status response owns the entries in the rolling membership log."""
    session = ClosedLoopCoordinator()
    session.configure(bio=BiometricsAnalyzer())
    session.start()
    session.on_data({"eeg_channels": [_wave(10.0)]})
    [entry] = session.status()["eeg_membership_log"]
    assert entry["event"] == "joined"
    entry["event"] = "excluded"
    assert session.status()["eeg_membership_log"][0]["event"] == "joined"


def test_admission_receipts_cannot_be_rewritten_by_a_reader() -> None:
    """Keep the original decision even when the caller edits a returned receipt."""
    session = ClosedLoopCoordinator()
    session.start()
    session.on_data(_replay_frame())
    [receipt] = session.trust_receipts(1)
    assert receipt["admission"] == "admit"
    receipt["admission"] = "off"
    assert session.trust_receipts()[0]["admission"] == "admit"


@pytest.mark.parametrize("limit", [0, -1])
def test_nonpositive_limits_return_no_receipts(limit: int) -> None:
    """A request for no records cannot disclose the whole buffer or a suffix."""
    session = ClosedLoopCoordinator()
    session.start()
    session.on_data(_replay_frame())
    session.on_data(_replay_frame(sequence=2, ticks=100))
    assert len(session.trust_receipts()) == 2
    assert session.trust_receipts(limit) == []
    assert session.history(limit) == []


def test_flat_channels_are_excluded_even_when_the_window_is_full() -> None:
    """A disconnected electrode cannot supply focus or command a retune."""
    session = _real_loop(BiometricsAnalyzer())
    assert session.on_data({"eeg_channels": [[0.5] * 256]}) is None
    estimate = must(session.eeg_combination())
    assert estimate["contributors"] == [] and estimate["focus"] is None
    assert estimate["excluded"] == [
        {"stream": "unlabelled", "reason": "quality_no_usable_channels"}
    ]
    log = session.status()["eeg_membership_log"]
    assert log[0]["event"] == "excluded" and log[0]["reason"] == "quality_no_usable_channels"
    assert log[-1]["event"] == "eeg_combination_unavailable"
    assert session.history() == []


def test_lower_rate_headset_reports_focus_without_gamma() -> None:
    """A 128 Hz stream can resolve theta and alpha but cannot cover the full gamma band."""
    session = _real_loop(BiometricsAnalyzer())
    theta = _wave(6.0)[::2]
    event = must(session.on_data({"sample_rate": 128, "eeg_channels": [theta]}))
    estimate = event["eeg_combination"]
    [source] = estimate["contributors"]
    assert source["rate_hz"] == 128
    assert source["profile"]["theta"] > 0.99
    assert "gamma" not in source["profile"] and "gamma" not in estimate["combined"]
    assert event["outcomes"][0]["rule_name"] == "focus_low_smr"


if __name__ == "__main__":
    assert find_spec("fluctara_engine") is None
    _exercise_strap(ClosedLoopCoordinator())
