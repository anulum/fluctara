# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Closedloop Coordinator

from __future__ import annotations

import json
import math
import threading
import time
from typing import Any
from unittest.mock import MagicMock

import pytest

from fluctara.biometrics.processing import _HAS_RUST
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.trust import TrustPolicy
from fluctara.contracts.frames import QualityAnnotation, QualitySeverity, SignalFrame
from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from tests.closedloop_clock_support import PacedClock
from tests.unit._optional import must
from tests.unit._rr_series import rhythm


def test_defaults() -> None:
    c = ClosedLoopCoordinator()
    assert not c.is_running
    status = c.status()
    assert status["running"] is False
    assert status["adaptation_count"] == 0


def test_configure_attaches_engines() -> None:
    c = ClosedLoopCoordinator()
    mock_evs = MagicMock()
    mock_bio = MagicMock()
    mock_entrainment = MagicMock()
    c.configure(evs=mock_evs, bio=mock_bio, entrainment=mock_entrainment)
    status = c.status()
    assert status["has_evs"] is True
    assert status["has_bio"] is True
    assert status["has_entrainment"] is True


def test_start_stop() -> None:
    c = ClosedLoopCoordinator()
    c.start()
    assert c.is_running
    c.stop()
    assert not c.is_running


def test_on_data_returns_none_when_stopped() -> None:
    c = ClosedLoopCoordinator()
    result = c.on_data({"eeg_channels": [[0.1] * 256]})
    assert result is None


def test_on_data_routes_to_evs() -> None:
    c = ClosedLoopCoordinator()
    mock_evs = MagicMock()
    mock_evs.add_sample = MagicMock(return_value=None)
    c.configure(evs=mock_evs)
    c.start()
    c.on_data({"eeg_channels": [[0.5, 0.6, 0.7]]})
    assert mock_evs.add_sample.call_count == 3


def test_on_data_accepts_canonical_signal_frame() -> None:
    coordinator = ClosedLoopCoordinator()
    mock_evs = MagicMock()
    mock_evs.add_sample = MagicMock(return_value=None)
    coordinator.configure(evs=mock_evs)
    coordinator.start()
    frame = SignalFrameFactory(
        stream_id="replay.stream",
        source_id="replay.source",
        source_kind="replay.fixture",
        channels=[SignalChannel("eeg", "eeg.potential", "uV")],
        sample_rate_hz=256,
        epoch_id="replay-epoch",
        simulated=True,
        uncertainty_ns=0,
    ).build([[0.1, 0.2, 0.3]], ticks=0, sequence=1)
    coordinator.on_data(frame)
    assert mock_evs.add_sample.call_count == 3


def test_on_data_routes_to_biometrics() -> None:
    """A full window is read once at the adaptation tick; RR intervals are still recorded."""
    c = ClosedLoopCoordinator()
    mock_bio = MagicMock()
    mock_bio.eeg_band_powers = MagicMock(
        return_value={"delta": 0.1, "theta": 0.2, "alpha": 0.5, "beta": 0.2, "smr": 0.1}
    )
    mock_bio.analyze_hrv = MagicMock(return_value=None)
    mock_bio.add_rr_interval = MagicMock()
    c.configure(bio=mock_bio)
    c.start()
    c.on_data({"eeg_channels": [[float(i % 13) - 6.0 for i in range(256)]], "hr_rr_ms": 800.0})
    mock_bio.eeg_band_powers.assert_called_once()
    mock_bio.add_rr_interval.assert_called_once_with(800.0)


def test_adaptation_event_on_rule_trigger() -> None:
    c = ClosedLoopCoordinator()
    mock_evs = MagicMock()
    mock_evs.add_sample = MagicMock(return_value={"evs_score": 45.0})
    mock_loop = MagicMock()
    mock_loop.evaluate_rules = MagicMock(return_value=[{"action": "adjust_frequency", "value": 12}])
    c.configure(evs=mock_evs, loop_engine=mock_loop)
    c.start()

    event = c.on_data({"eeg_channels": [[0.5]]})
    assert event is not None
    assert "adjust_frequency" in event["action"]
    assert len(c.history()) == 1


def test_history_accumulates() -> None:
    c = ClosedLoopCoordinator()
    mock_loop = MagicMock()
    mock_loop.evaluate_rules = MagicMock(return_value=[{"action": "log"}])
    c.configure(loop_engine=mock_loop)
    c.start()

    for _ in range(5):
        c.on_data({"eeg_channels": [[0.1]]})
    assert len(c.history(10)) == 5


def test_history_is_capped_to_recent_events() -> None:
    c = ClosedLoopCoordinator()
    mock_loop = MagicMock()
    mock_loop.evaluate_rules = MagicMock(return_value=[{"action": "log"}])
    c.configure(loop_engine=mock_loop)
    c.start()

    for _ in range(ClosedLoopCoordinator.MAX_HISTORY + 1):
        c.on_data({"eeg_channels": [[0.1]]})
    assert len(c.history(ClosedLoopCoordinator.MAX_HISTORY + 1)) == c.MAX_HISTORY


def test_hrv_metrics_are_passed_to_loop_engine() -> None:
    """The analyzer's keys (rmssd_ms, mean_hr_bpm) become stress and arousal, in rule order."""
    c = ClosedLoopCoordinator()
    mock_bio = MagicMock()
    mock_bio.analyze_hrv = MagicMock(
        return_value={"rmssd_ms": 42.0, "sdnn_ms": 55.0, "mean_hr_bpm": 72.0}
    )
    mock_loop = MagicMock()
    mock_loop.evaluate_rules = MagicMock(return_value=[{"action": "log"}])
    c.configure(bio=mock_bio, loop_engine=mock_loop)
    c.start()

    event = c.on_data({"hr_rr_ms": 810.0})

    assert event is not None
    assert event["metrics"] == {
        "stress": pytest.approx(0.16),
        "coherence": None,
        "focus": None,
        "arousal": 0.5,
    }
    vector = mock_loop.evaluate_rules.call_args.args[0]
    assert vector[0] == pytest.approx(0.16) and vector[3] == 0.5
    assert math.isnan(vector[1]) and math.isnan(vector[2])
    mock_bio.add_rr_interval.assert_called_once_with(810.0)


def test_biometrics_reads_full_channels_as_relative_powers_without_rr_interval() -> None:
    """Focus is computed from relative powers of the full channels; a short one is skipped."""
    c = ClosedLoopCoordinator()
    mock_bio = MagicMock()
    mock_bio.eeg_band_powers = MagicMock(
        return_value={"delta": 0.0, "theta": 0.25, "alpha": 0.07, "beta": 0.0, "smr": 0.0}
    )
    mock_bio.analyze_hrv = MagicMock(return_value=None)
    mock_loop = MagicMock()
    mock_loop.evaluate_rules = MagicMock(return_value=[{"action": "log"}])
    c.configure(bio=mock_bio, loop_engine=mock_loop)
    c.start()
    full = [float(i % 13) - 6.0 for i in range(256)]
    event = c.on_data({"eeg_channels": [[0.1] * 4, full]})
    assert event is not None
    # Relative powers over delta..beta: alpha 0.07/0.32, theta 0.25/0.32; focus a/(t + 0.01).
    assert event["metrics"]["focus"] == pytest.approx((0.07 / 0.32) / (0.25 / 0.32 + 0.01))
    mock_bio.eeg_band_powers.assert_called_once_with(full, sample_rate=256.0)
    mock_bio.add_rr_interval.assert_not_called()


def test_short_eeg_channels_skip_band_power_extraction() -> None:
    """A packet shorter than the adaptation tick computes no bands and runs no rules yet."""
    c = ClosedLoopCoordinator()
    mock_bio = MagicMock()
    mock_bio.eeg_band_powers = MagicMock(return_value={"theta": 0.25})
    mock_bio.analyze_hrv = MagicMock(return_value=None)
    mock_loop = MagicMock()
    mock_loop.evaluate_rules = MagicMock(return_value=[{"action": "log"}])
    c.configure(bio=mock_bio, loop_engine=mock_loop)
    c.start()
    event = c.on_data({"eeg_channels": [[0.1] * 4, [0.2] * 16]})
    assert event is None
    mock_bio.eeg_band_powers.assert_not_called()
    mock_loop.evaluate_rules.assert_not_called()


def test_thread_safety() -> None:
    c = ClosedLoopCoordinator()
    mock_loop = MagicMock()
    mock_loop.evaluate_rules = MagicMock(return_value=[{"action": "log"}])
    c.configure(loop_engine=mock_loop)
    c.start()

    errors = []

    def worker() -> Any:
        try:
            for _ in range(20):
                c.on_data({"eeg_channels": [[0.1]]})
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors


def test_status_reflects_state() -> None:
    c = ClosedLoopCoordinator()
    c.start()
    assert c.status()["running"] is True
    c.stop()
    assert c.status()["running"] is False


def _outcome(param_index: int, adjustment: float, confidence: float, name: str = "r") -> Any:
    """One Rust AdaptationEngine outcome dict."""
    return {
        "rule_name": name,
        "param_index": param_index,
        "adjustment": adjustment,
        "confidence": confidence,
    }


def _freq_loop(*outcomes: object) -> Any:
    """A mock loop engine yielding the Rust AdaptationEngine outcome schema."""
    loop = MagicMock()
    loop.evaluate_rules = MagicMock(return_value=list(outcomes))
    return loop


def test_rust_schema_outcome_adjusts_target_frequency() -> None:
    c = ClosedLoopCoordinator(base_frequency=10.0)
    c.configure(loop_engine=_freq_loop(_outcome(0, 2.5, 0.9)))
    c.start()
    event = c.on_data({"eeg_channels": [[0.1]]})
    assert must(event)["action"] == "adjust_frequency:12.5"
    assert c.status()["target_frequency"] == 12.5
    assert c.status()["frequency_adjustment_count"] == 1


def test_frequency_clamped_to_band() -> None:
    c = ClosedLoopCoordinator(base_frequency=10.0)
    c.configure(loop_engine=_freq_loop(_outcome(0, -100.0, 1.0)))
    c.start()
    event = c.on_data({"eeg_channels": [[0.1]]})
    assert must(event)["action"] == f"adjust_frequency:{ClosedLoopCoordinator.MIN_HZ}"


def test_highest_confidence_frequency_outcome_wins() -> None:
    c = ClosedLoopCoordinator(base_frequency=10.0)
    c.configure(
        loop_engine=_freq_loop(
            _outcome(0, 1.0, 0.2, "weak"),
            _outcome(0, 4.0, 0.95, "strong"),
        )
    )
    c.start()
    event = c.on_data({"eeg_channels": [[0.1]]})
    assert must(event)["action"] == "adjust_frequency:14.0"


def test_non_frequency_param_index_yields_no_action() -> None:
    c = ClosedLoopCoordinator()
    c.configure(loop_engine=_freq_loop(_outcome(1, 2.0, 1.0, "amp")))
    c.start()
    event = c.on_data({"eeg_channels": [[0.1]]})
    assert must(event)["action"] == "no_action"


def test_switch_protocol_outcome_is_reported() -> None:
    c = ClosedLoopCoordinator()
    mock_loop = MagicMock()
    mock_loop.evaluate_rules = MagicMock(
        return_value=[{"action": "switch_protocol", "protocol_id": "sleep-reset"}]
    )
    c.configure(loop_engine=mock_loop)
    c.start()
    event = c.on_data({"eeg_channels": [[0.1]]})
    assert must(event)["action"] == "switch_protocol:sleep-reset"


def test_start_resets_target_to_base() -> None:
    c = ClosedLoopCoordinator(base_frequency=10.0)
    c.configure(loop_engine=_freq_loop(_outcome(0, 3.0, 1.0)))
    c.start()
    c.on_data({"eeg_channels": [[0.1]]})
    assert c.status()["target_frequency"] == 13.0
    assert c.status()["frequency_adjustment_count"] == 1
    c.stop()
    c.start()
    assert c.status()["target_frequency"] == 10.0
    assert c.status()["frequency_adjustment_count"] == 0


def test_configure_sets_base_frequency() -> None:
    c = ClosedLoopCoordinator()
    c.configure(base_frequency=6.0)
    c.start()
    assert c.status()["target_frequency"] == 6.0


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
    coordinator = ClosedLoopCoordinator()
    mock_evs = MagicMock()
    mock_evs.add_sample = MagicMock(return_value=None)
    mock_loop = MagicMock()
    mock_loop.evaluate_rules = MagicMock(return_value=[{"action": "adjust_frequency", "value": 1}])
    coordinator.configure(evs=mock_evs, loop_engine=mock_loop)
    coordinator.start()

    frame = _replay_frame()
    frame.quality.append(
        QualityAnnotation(channel_index=0, code="artefact", severity=QualitySeverity.INVALID)
    )
    result = coordinator.on_data(frame)

    assert result is None
    assert mock_evs.add_sample.call_count == 0
    assert mock_loop.evaluate_rules.call_count == 0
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
    coordinator.configure(evs=MagicMock(add_sample=MagicMock(return_value=None)))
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
    coordinator.configure(evs=MagicMock(add_sample=MagicMock(return_value=None)))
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
    coordinator.configure(evs=MagicMock(add_sample=MagicMock(return_value=None)))
    coordinator.start()

    over_cap = ClosedLoopCoordinator.MAX_HISTORY + 5
    for index in range(over_cap):
        # Every frame skips a stream position, so every one is receipted.
        coordinator.on_data(_replay_frame(sequence=index * 3 + 3, ticks=(index + 1) * 100))

    assert coordinator.status()["trust_receipt_count"] == ClosedLoopCoordinator.MAX_HISTORY
    assert len(coordinator.trust_receipts(n=over_cap)) == ClosedLoopCoordinator.MAX_HISTORY


class _RecordingEvs:
    """EVS stand-in that records targets and samples and never scores."""

    def __init__(self) -> None:
        self.targets: list[float] = []
        self.samples: list[float] = []

    def set_target(self, hz: float) -> None:
        self.targets.append(hz)

    def add_sample(self, voltage: float) -> None:
        self.samples.append(voltage)


class _RecordingBio:
    """Biometrics stand-in that records RR intervals."""

    def __init__(self) -> None:
        self.rr: list[float] = []

    def add_rr_interval(self, rr_ms: float) -> None:
        self.rr.append(rr_ms)

    def analyze_hrv(self) -> None:
        return None

    def eeg_band_powers(self, signal: list[float]) -> dict[str, float]:
        return {}


def test_start_points_the_scorer_at_the_base_frequency() -> None:
    """The scorer scores nothing without a target, so start gives it the played frequency."""
    coordinator = ClosedLoopCoordinator()
    evs = _RecordingEvs()
    coordinator.configure(evs=evs, base_frequency=6.0)
    coordinator.start()
    assert evs.targets == [6.0]


def test_frequency_changes_move_the_scorer_target_only_when_the_beat_changes() -> None:
    """Each applied change re-targets the scorer; a no-op or clamped change does not."""
    coordinator = ClosedLoopCoordinator()
    evs = _RecordingEvs()
    coordinator.configure(evs=evs, base_frequency=10.0)
    coordinator.start()
    assert coordinator._apply_frequency_delta(1.5) == 11.5
    assert coordinator._apply_frequency_delta(0.0) == 11.5
    assert evs.targets == [10.0, 11.5]

    top = ClosedLoopCoordinator()
    top_evs = _RecordingEvs()
    top.configure(evs=top_evs, base_frequency=ClosedLoopCoordinator.MAX_HZ)
    top.start()
    assert top._apply_frequency_delta(5.0) == ClosedLoopCoordinator.MAX_HZ
    assert top_evs.targets == [ClosedLoopCoordinator.MAX_HZ]


def test_evaluate_ingested_never_feeds_the_engines() -> None:
    """A packet the caller already fed is evaluated, not fed a second time."""
    coordinator = ClosedLoopCoordinator()
    evs = _RecordingEvs()
    bio = _RecordingBio()
    coordinator.configure(evs=evs, bio=bio)
    coordinator.start()
    packet = {"eeg_channels": [[0.1] * 300], "hr_rr_ms": 800.0}
    assert coordinator.evaluate_ingested(packet, {"evs_score": 50.0}) is None
    assert evs.samples == []
    assert bio.rr == []


def test_on_data_feeds_each_sample_once() -> None:
    """The ungated path feeds every EEG sample and the RR interval exactly once."""
    coordinator = ClosedLoopCoordinator()
    evs = _RecordingEvs()
    bio = _RecordingBio()
    coordinator.configure(evs=evs, bio=bio)
    coordinator.start()
    coordinator.on_data({"eeg_channels": [[0.1, 0.2]], "hr_rr_ms": 800.0})
    assert evs.samples == [0.1, 0.2]
    assert bio.rr == [800.0]


def test_evaluate_ingested_is_inert_until_started() -> None:
    """Before start (or after stop) nothing is evaluated."""
    coordinator = ClosedLoopCoordinator()
    assert coordinator.evaluate_ingested({"eeg_channels": [[0.1]]}, None) is None


class _WindowRecordingBio(_RecordingBio):
    """Biometrics stand-in that records every window band powers were asked for."""

    def __init__(self) -> None:
        super().__init__()
        self.windows: list[list[float]] = []

    def eeg_band_powers(
        self, signal: list[float], sample_rate: float | None = None
    ) -> dict[str, float]:
        del sample_rate
        self.windows.append(list(signal))
        return {"delta": 0.1, "theta": 0.1, "alpha": 1.0, "beta": 0.1, "smr": 0.1}


def _started_with(bio: _WindowRecordingBio) -> ClosedLoopCoordinator:
    coordinator = ClosedLoopCoordinator(monotonic=PacedClock())
    coordinator.configure(bio=bio)
    coordinator.start()
    return coordinator


def test_small_packets_fill_a_window_before_bands_are_computed() -> None:
    """Live adapters send ~25 samples a packet; bands use the latest full window."""
    bio = _WindowRecordingBio()
    coordinator = _started_with(bio)
    samples = [float(i) for i in range(260)]
    for start in range(0, 234, 26):
        coordinator.evaluate_ingested({"eeg_channels": [samples[start : start + 26]]}, None)
    assert bio.windows == []
    coordinator.evaluate_ingested({"eeg_channels": [samples[234:260]]}, None)
    assert bio.windows == [samples[4:260]]


def test_start_discards_the_previous_sessions_samples() -> None:
    """A new session does not compute bands from samples of the one before."""
    bio = _WindowRecordingBio()
    coordinator = _started_with(bio)
    coordinator.evaluate_ingested({"eeg_channels": [[0.5] * 200]}, None)
    coordinator.start()
    coordinator.evaluate_ingested({"eeg_channels": [[0.5] * 100]}, None)
    assert bio.windows == []


def test_a_channel_that_has_not_filled_its_window_is_passed_over() -> None:
    """Every full channel is read at the tick; a channel that has not filled is passed over."""
    bio = _WindowRecordingBio()
    coordinator = _started_with(bio)
    full = [float(i % 13) - 6.0 for i in range(256)]
    coordinator.evaluate_ingested({"eeg_channels": [[], full, list(reversed(full))]}, None)
    assert bio.windows == [full, list(reversed(full))]


def _real_loop(bio: Any = None) -> ClosedLoopCoordinator:
    """A started coordinator on the production rule engine (and analyzer, if given)."""
    from fluctara.biometrics.processing import ClosedLoopController

    coordinator = ClosedLoopCoordinator()
    coordinator.configure(loop_engine=ClosedLoopController(), bio=bio)
    coordinator.start()
    return coordinator


def _analyzer_with(rr: list[float]) -> Any:
    from fluctara.biometrics.processing import BiometricsAnalyzer

    analyzer = BiometricsAnalyzer()
    for interval in rr:
        analyzer.add_rr_interval(interval)
    return analyzer


@pytest.mark.skipif(not _HAS_RUST, reason="requires the Rust extension")
class TestProductionRulesReadTheRightMetrics:
    """The compiled rules read index 0 stress, 1 coherence, 2 focus, 3 arousal."""

    def test_missing_inputs_fire_no_rule(self) -> None:
        """No HRV, no EEG, no RR window: nothing to adapt to (formerly two rules fired on zeros)."""
        assert _real_loop().evaluate_ingested({}, None) is None

    def test_a_high_evs_score_is_not_read_as_stress(self) -> None:
        """A relaxed heart and a well-entrained brain call for no change."""
        relaxed = _analyzer_with([950.0, 1050.0] * 15)
        assert _real_loop(relaxed).evaluate_ingested({}, {"evs_score": 0.95}) is None

    def test_a_stressed_heart_fires_the_stress_rule(self) -> None:
        stressed = _analyzer_with([580.0, 582.0] * 15)  # 103 bpm, RMSSD 2 ms
        event = _real_loop(stressed).evaluate_ingested({}, None)
        assert event is not None
        assert event["metrics"]["stress"] > 0.7
        assert event["metrics"]["arousal"] == 0.9
        fired = {outcome["rule_name"] for outcome in event["outcomes"]}
        assert fired == {"stress_high_reduce_freq", "arousal_high_alpha"}
        json.dumps(event, allow_nan=False)

    def test_coherence_comes_from_the_streamed_rr_window(self) -> None:
        """A resonance rhythm keeps the coherence rule quiet; beat-to-beat alternation fires it."""
        resonant = _real_loop()
        assert all(resonant.evaluate_ingested({"hr_rr_ms": rr}, None) is None for rr in rhythm(60))
        coherence = resonant._rule_metrics(None, None)["coherence"]
        assert coherence is not None and coherence > 0.6

        irregular = _real_loop()
        events = [
            irregular.evaluate_ingested({"hr_rr_ms": 800.0 if i % 2 else 900.0}, None)
            for i in range(60)
        ]
        fired = [event for event in events if event is not None]
        assert len(fired) == 1
        assert fired[0]["outcomes"][0]["rule_name"] == "coherence_low_schumann"
        assert fired[0]["metrics"]["coherence"] < 0.4

    def test_start_clears_the_rr_window(self) -> None:
        coordinator = _real_loop()
        for rr in rhythm(60):
            coordinator.evaluate_ingested({"hr_rr_ms": rr}, None)
        coordinator.start()
        assert coordinator._rule_metrics(None, None)["coherence"] is None

    def test_unusable_inputs_are_unavailable(self) -> None:
        coordinator = _real_loop()
        coordinator.evaluate_ingested({"hr_rr_ms": "810"}, None)
        metrics = coordinator._rule_metrics({"rmssd_ms": math.inf, "mean_hr_bpm": True}, None)
        assert metrics == {"stress": None, "coherence": None, "focus": None, "arousal": None}


def test_latched_off_holds_legacy_mapping_and_evaluate_ingested_commands() -> None:
    """Once latched OFF, legacy dict packets and evaluate_ingested emit no commands."""
    coordinator = ClosedLoopCoordinator()
    coordinator.start()
    assert coordinator.on_data({"rr_intervals_ms": [800.0, 820.0]}) is None

    # Frame 3 establishes the stream baseline; four subsequent sequence gaps latch OFF.
    for index, sequence in enumerate((3, 6, 9, 12, 15), start=1):
        assert coordinator.on_data(_replay_frame(sequence=sequence, ticks=index * 100)) is None
    assert coordinator.status()["control_admission_off"] is True

    evs = _RecordingEvs()
    bio = _RecordingBio()
    mock_loop = MagicMock()
    mock_loop.evaluate_rules = MagicMock(
        return_value=[{"action": "adjust_frequency", "value": 9.0}]
    )
    coordinator.configure(evs=evs, bio=bio, loop_engine=mock_loop)
    receipts_before = len(coordinator.trust_receipts(n=50))

    assert coordinator.on_data({"eeg_channels": [[0.5] * 256], "hr_rr_ms": 820.0}) is None
    assert (
        coordinator.evaluate_ingested({"eeg_channels": [[0.5] * 256]}, {"evs_score": 90.0}) is None
    )
    assert evs.samples == []
    assert bio.rr == []
    assert mock_loop.evaluate_rules.call_count == 0
    assert coordinator.history() == []
    receipts_after = coordinator.trust_receipts(n=50)
    assert len(receipts_after) == receipts_before + 2
    assert receipts_after[-1]["reason"] == "latched_off"


def test_coordinator_sensor_bus_routes_ibi_frame_and_kuramoto_observations() -> None:
    """Canonical RR SignalFrame feeds multi-beat HRV, updates Kuramoto H_ik, and unplugs cleanly."""
    from fluctara.devices.sensor_projector import (
        ChannelProjectionConfig,
        SensorBusRouter,
        SensorProjectorBridge,
    )
    from fluctara.scpn.bridge import CompiledKuramotoBridge
    from fluctara.scpn.kuramoto_compiler import KuramotoProtocolCompiler

    coordinator = ClosedLoopCoordinator()
    coordinator._sensor_bus = SensorBusRouter(projector=SensorProjectorBridge(prefer_rust=False))
    evs = _RecordingEvs()
    bio = _RecordingBio()
    coordinator.configure(evs=evs, bio=bio)
    kuramoto = CompiledKuramotoBridge(KuramotoProtocolCompiler.compile(seed=11))
    coordinator.attach_kuramoto(kuramoto)
    coordinator.configure_sensor_channel(
        "ble.hr",
        0,
        ChannelProjectionConfig(mode="auto", transport_latency_s=0.010, kuramoto_obs_idx=0),
    )
    coordinator.start()

    rr_frame = SignalFrameFactory(
        stream_id="ble.hr",
        source_id="strap-1",
        source_kind="wearable.ble",
        channels=[SignalChannel("rr", "cardiac.rr_interval", "ms")],
        sample_rate_hz=1,
        epoch_id="ep-ble",
        simulated=True,
        uncertainty_ns=1_000_000,
    ).build([[810.0, 825.0]], ticks=1_000_000_000, sequence=1)

    coordinator.on_data(rr_frame)
    assert evs.samples == []
    assert bio.rr == [810.0, 825.0]
    assert kuramoto.snapshot()["active_observations"] == 1
    status = coordinator.status()
    assert status["active_sensor_streams"] == 1
    assert status["has_kuramoto"] is True
    assert coordinator.sensor_bus_summary()["active_stream_count"] == 1

    # Untrusted frame holds the bound Kuramoto slot back to quality 0.0
    bad_frame = SignalFrameFactory(
        stream_id="ble.hr",
        source_id="strap-1",
        source_kind="wearable.ble",
        channels=[SignalChannel("rr", "cardiac.rr_interval", "ms")],
        sample_rate_hz=1,
        epoch_id="ep-ble",
        simulated=True,
        uncertainty_ns=1_000_000,
    ).build(
        [[830.0]],
        ticks=2_000_000_000,
        sequence=2,
        quality=[QualityAnnotation(code="lead_off", severity=QualitySeverity.INVALID)],
    )
    assert coordinator.on_data(bad_frame) is None
    assert kuramoto.snapshot()["active_observations"] == 0

    good_again = SignalFrameFactory(
        stream_id="ble.hr",
        source_id="strap-1",
        source_kind="wearable.ble",
        channels=[SignalChannel("rr", "cardiac.rr_interval", "ms")],
        sample_rate_hz=1,
        epoch_id="ep-ble",
        simulated=True,
        uncertainty_ns=1_000_000,
    ).build([[820.0]], ticks=3_000_000_000, sequence=3)
    coordinator.on_data(good_again)
    assert kuramoto.snapshot()["active_observations"] == 1

    detached = coordinator.unplug_sensor_stream("ble.hr")
    assert detached[0][0] == 0
    assert kuramoto.snapshot()["active_observations"] == 0
