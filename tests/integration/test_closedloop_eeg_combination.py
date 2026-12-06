# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Concurrent EEG headsets combined once per adaptation tick
"""Concurrent EEG headsets give one combined relative band estimate per adaptation tick.

Real engines, real frames from :class:`SignalFrameFactory`, and a wall clock the test drives.
Each case is one of the design's validation cases: equal, conflicting, noisy, dropping and
different-rate headsets, a gain mismatch, the tick cadence, no usable stream, replay beside
live, provenance, and a buffered burst in live and in replay.
"""

from __future__ import annotations

import math
import random
import time
from collections.abc import Sequence
from typing import Any

import pytest

from fluctara.biometrics.processing import BiometricsAnalyzer, ClosedLoopController
from fluctara.closedloop import combination as combo
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.devices.frames import SignalChannel, SignalFrameFactory

ALPHA_HZ = 10.0
THETA_HZ = 6.0


class _Clock:
    """A wall clock that advances by ``step`` seconds each time it is read."""

    def __init__(self, step: float) -> None:
        self.now = 1000.0
        self.step = step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


class _CountingLoop(ClosedLoopController):
    """The real rule engine, counting how often the rules are evaluated."""

    def __init__(self) -> None:
        super().__init__(calibration_s=0.0, cooldown_s=0.0)
        self.evaluations = 0

    def evaluate_rules(self, metrics: list[float], time_s: float) -> Any:
        """Count one evaluation and run the real rules."""
        self.evaluations += 1
        return super().evaluate_rules(metrics, time_s)


class _Stream:
    """One headset: a frame factory and a multi-channel signal generator."""

    def __init__(
        self,
        stream_id: str,
        rate: float,
        *,
        hz: float = ALPHA_HZ,
        channels: int = 4,
        gain: float = 1.0,
        source_kind: str = "brainflow.eeg",
        simulated: bool = False,
        sites: tuple[str | None, ...] = (),
    ) -> None:
        self.rate = rate
        self.hz = hz
        self.gain = gain
        self.n_channels = channels
        self.sent = 0
        self.sequence = 0
        self.flat = False
        self.random = random.Random(stream_id)
        self.factory = SignalFrameFactory(
            stream_id=stream_id,
            source_id=stream_id,
            source_kind=source_kind,
            channels=[
                SignalChannel(
                    f"eeg.channel.{i}",
                    "eeg.potential",
                    "uV",
                    body_site=sites[i] if i < len(sites) else None,
                )
                for i in range(channels)
            ],
            sample_rate_hz=rate,
            epoch_id=f"epoch-{stream_id}",
            simulated=simulated,
        )

    def packet(self, seconds: float) -> Any:
        """Build the next ``seconds`` of the headset's signal as one canonical frame."""
        n = round(self.rate * seconds)
        data: list[list[float]] = []
        for c in range(self.n_channels):
            row = []
            for i in range(self.sent, self.sent + n):
                t = i / self.rate
                value = 20.0 * math.sin(2 * math.pi * self.hz * t + c) + 3.0 * math.sin(
                    2 * math.pi * 20.0 * t
                )
                value += self.random.gauss(0.0, 0.5)
                row.append(0.0 if self.flat else self.gain * value)
            data.append(row)
        self.sent += n
        self.sequence += 1
        return self.factory.build(data, ticks=time.monotonic_ns(), sequence=self.sequence)


def _coordinator(clock: _Clock | None = None) -> tuple[ClosedLoopCoordinator, _CountingLoop]:
    coordinator = ClosedLoopCoordinator(monotonic=clock or _Clock(step=1.0))
    loop = _CountingLoop()
    loop.start()
    coordinator.configure(bio=BiometricsAnalyzer(), loop_engine=loop)
    coordinator.start()
    return coordinator, loop


def _run(
    coordinator: ClosedLoopCoordinator,
    streams: Sequence[_Stream],
    seconds: float,
    packet_s: float = 0.1,
) -> None:
    """Send ``seconds`` of data from every stream, interleaved packet by packet."""
    for _ in range(round(seconds / packet_s)):
        for stream in streams:
            coordinator.on_data(stream.packet(packet_s))


def _profile(stream: _Stream, seconds: float = 2.0) -> dict[str, float]:
    """The combined profile one headset gives on its own."""
    coordinator, _ = _coordinator()
    _run(coordinator, [stream], seconds)
    combination = coordinator.eeg_combination()
    coordinator.stop()
    assert combination is not None and combination["combined"] is not None
    return dict(combination["combined"])


def _events(coordinator: ClosedLoopCoordinator, event: str) -> list[dict[str, Any]]:
    return [e for e in coordinator.status()["eeg_membership_log"] if e["event"] == event]


def test_v1_two_equal_headsets_combine_to_either_one() -> None:
    """Same signal on two headsets: equal weights and the single-headset profile."""
    single = _profile(_Stream("eeg:solo", 256.0))
    coordinator, _ = _coordinator()
    _run(coordinator, [_Stream("eeg:a", 256.0), _Stream("eeg:b", 256.0)], 2.0)
    combination = coordinator.eeg_combination()
    coordinator.stop()
    assert combination is not None
    assert {c["stream"]: c["weight"] for c in combination["contributors"]} == {
        "stream:eeg:a": 0.5,
        "stream:eeg:b": 0.5,
    }
    for band in combo.RELATIVE_BANDS:
        assert combination["combined"][band] == pytest.approx(single[band], abs=0.02)


def test_v2_conflicting_headsets_pool_their_channels() -> None:
    """An alpha headset and a theta headset pool to the channel-weighted mean."""
    alpha = _profile(_Stream("eeg:alpha-solo", 256.0, hz=ALPHA_HZ))
    theta = _profile(_Stream("eeg:theta-solo", 256.0, hz=THETA_HZ))
    coordinator, _ = _coordinator()
    _run(
        coordinator,
        [_Stream("eeg:alpha", 256.0, hz=ALPHA_HZ), _Stream("eeg:theta", 256.0, hz=THETA_HZ)],
        2.0,
    )
    combination = coordinator.eeg_combination()
    coordinator.stop()
    assert combination is not None
    for band in ("alpha", "theta"):
        expected = (alpha[band] + theta[band]) / 2
        assert combination["combined"][band] == pytest.approx(expected, abs=0.02)
    combined = combination["combined"]
    assert combination["focus"] == pytest.approx(
        combo.focus_from_relative(combined["alpha"], combined["theta"]), abs=1e-6
    )


def test_v3_an_unusable_headset_is_excluded_and_rejoins_after_two_good_ticks() -> None:
    """A disconnected (flat) headset is excluded; it contributes again after two good ticks."""
    a, b = _Stream("eeg:clean", 256.0), _Stream("eeg:disconnected", 256.0)
    single = _profile(_Stream("eeg:clean-solo", 256.0))
    coordinator, _ = _coordinator()
    b.flat = True
    _run(coordinator, [a, b], 3.0)
    combination = coordinator.eeg_combination()
    assert combination is not None
    assert [c["stream"] for c in combination["contributors"]] == ["stream:eeg:clean"]
    assert {"stream": "stream:eeg:disconnected", "reason": "quality_no_usable_channels"} in (
        combination["excluded"]
    )
    for band in combo.RELATIVE_BANDS:
        assert combination["combined"][band] == pytest.approx(single[band], abs=0.02)

    b.flat = False
    _run(coordinator, [a, b], 1.0)  # first good tick: not yet
    combination = coordinator.eeg_combination()
    assert combination is not None
    assert [c["stream"] for c in combination["contributors"]] == ["stream:eeg:clean"]
    _run(coordinator, [a, b], 1.0)  # second good tick: rejoined
    combination = coordinator.eeg_combination()
    coordinator.stop()
    assert combination is not None
    assert len(combination["contributors"]) == 2
    assert [e["stream"] for e in _events(coordinator, "rejoined")] == ["stream:eeg:disconnected"]


def test_v4_a_dropping_headset_goes_stale_realigns_and_rejoins() -> None:
    """A headset that stops is stale; when it resumes it is realigned and rejoins."""
    a, b = _Stream("eeg:steady", 256.0), _Stream("eeg:dropping", 256.0)
    coordinator, _ = _coordinator()
    _run(coordinator, [a, b], 2.0)
    _run(coordinator, [a], 3.0)
    combination = coordinator.eeg_combination()
    assert combination is not None
    assert [c["stream"] for c in combination["contributors"]] == ["stream:eeg:steady"]
    assert {"stream": "stream:eeg:dropping", "reason": "stale"} in combination["excluded"]

    _run(coordinator, [a, b], 4.0)
    combination = coordinator.eeg_combination()
    coordinator.stop()
    assert combination is not None
    assert len(combination["contributors"]) == 2
    # It falls behind (unaligned), then stops counting (stale); on resuming it is realigned.
    assert [e["reason"] for e in _events(coordinator, "excluded")] == [
        "unaligned",
        "stale",
        "realigned",
    ]
    assert [e["stream"] for e in _events(coordinator, "rejoined")] == ["stream:eeg:dropping"]


@pytest.mark.parametrize(("low", "high"), [(128.0, 256.0), (256.0, 500.0)])
def test_v5_headsets_at_different_rates_give_the_same_profile(low: float, high: float) -> None:
    """The 0.5–30 Hz denominator makes rates comparable; gamma needs every rate >= 200 Hz."""
    slow, fast = _profile(_Stream("eeg:slow-solo", low)), _profile(_Stream("eeg:fast-solo", high))
    for band in combo.RELATIVE_BANDS:
        assert slow[band] == pytest.approx(fast[band], abs=0.03)
    coordinator, _ = _coordinator()
    _run(coordinator, [_Stream("eeg:slow", low), _Stream("eeg:fast", high)], 2.0)
    combination = coordinator.eeg_combination()
    coordinator.stop()
    assert combination is not None
    assert len(combination["contributors"]) == 2
    assert ("gamma" in combination["combined"]) is (low >= combo.GAMMA_MIN_RATE_HZ)


def test_v6_a_gain_mismatch_does_not_move_the_estimate() -> None:
    """A headset at a tenth of the gain contributes the same relative profile and focus."""
    single = _profile(_Stream("eeg:unity-solo", 256.0))
    coordinator, _ = _coordinator()
    _run(coordinator, [_Stream("eeg:unity", 256.0), _Stream("eeg:tenth", 256.0, gain=0.1)], 2.0)
    combination = coordinator.eeg_combination()
    coordinator.stop()
    assert combination is not None
    for band in combo.RELATIVE_BANDS:
        assert combination["combined"][band] == pytest.approx(single[band], abs=0.01)


def test_v7_the_rules_run_once_per_tick_whatever_the_headset_count() -> None:
    """Two headsets at 10 packets per second for 10 s: ten evaluations, not two hundred."""
    coordinator, loop = _coordinator()
    _run(coordinator, [_Stream("eeg:a", 256.0), _Stream("eeg:b", 256.0)], 10.0)
    coordinator.stop()
    assert loop.evaluations == 10


def test_v8_no_usable_headset_means_no_eeg_adaptation() -> None:
    """Flat headsets leave focus unavailable, so the focus rule cannot fire."""
    a, b = _Stream("eeg:flat-a", 256.0), _Stream("eeg:flat-b", 256.0)
    a.flat = b.flat = True
    coordinator, loop = _coordinator()
    _run(coordinator, [a, b], 3.0)
    combination = coordinator.eeg_combination()
    coordinator.stop()
    assert combination is not None
    assert combination["focus"] is None
    assert combination["contributors"] == []
    assert loop.evaluations == 3
    assert _events(coordinator, "eeg_combination_unavailable")
    assert all(e is None or e["metrics"]["focus"] is None for e in coordinator.history(50))


def test_v9_a_replay_beside_live_headsets_never_contributes() -> None:
    """A replayed session's frames are listed as excluded and never combined."""
    live = _Stream("eeg:live", 256.0)
    replay = _Stream("eeg:replay", 256.0, source_kind="brainflow.playback.muse", simulated=True)
    coordinator, _ = _coordinator()
    for _ in range(20):
        coordinator.on_data(live.packet(0.1))
        coordinator.ingest_sensor_frame(replay.packet(0.1))
    combination = coordinator.eeg_combination()
    coordinator.stop()
    assert combination is not None
    assert [c["stream"] for c in combination["contributors"]] == ["stream:eeg:live"]
    assert {"stream": "stream:eeg:replay", "reason": "replay_not_commandable"} in (
        combination["excluded"]
    )


def test_v10_provenance_is_complete_bounded_and_cleared_by_start() -> None:
    """Each contributor names its channels, weight, window and profile; start() clears it all."""
    coordinator, _ = _coordinator()
    _run(coordinator, [_Stream("eeg:a", 256.0), _Stream("eeg:b", 500.0, channels=8)], 2.0)
    combination = coordinator.eeg_combination()
    assert combination is not None
    assert combination["rule"] == combo.RULE_ID
    assert combination["denominator_hz"] == [0.5, 30.0]
    by_stream = {c["stream"]: c for c in combination["contributors"]}
    assert by_stream["stream:eeg:b"]["channels"] == [f"eeg.channel.{i}" for i in range(8)]
    assert by_stream["stream:eeg:b"]["weight"] == pytest.approx(8 / 12)
    assert by_stream["stream:eeg:a"]["rate_hz"] == 256.0
    assert set(by_stream["stream:eeg:a"]["profile"]) >= set(combo.RELATIVE_BANDS)
    assert len(coordinator.status()["eeg_membership_log"]) <= coordinator.EEG_LOG_LENGTH
    coordinator.start()
    status = coordinator.status()
    assert coordinator.eeg_combination() is None
    assert (status["eeg_streams"], status["eeg_membership_log"], status["eeg_session_s"]) == (
        {},
        [],
        0.0,
    )
    coordinator.stop()


def test_a_lone_headset_sending_long_packets_still_contributes() -> None:
    """Alignment rules apply between headsets; a lone one with 1.2 s packets defines the clock."""
    coordinator, loop = _coordinator()
    _run(coordinator, [_Stream("eeg:chunky", 256.0)], 6.0, packet_s=1.2)
    combination = coordinator.eeg_combination()
    coordinator.stop()
    assert combination is not None
    assert [c["stream"] for c in combination["contributors"]] == ["stream:eeg:chunky"]
    assert loop.evaluations == 5


def _burst(simulated: bool) -> tuple[_CountingLoop, ClosedLoopCoordinator]:
    """One second of delivery, a 5 s gap, then the 5 s backlog delivered at once."""
    clock = _Clock(step=1.0)
    coordinator, loop = _coordinator(clock)
    kind = "replay.edf" if simulated else "brainflow.eeg"
    stream = _Stream("eeg:burst", 256.0, source_kind=kind, simulated=simulated)
    _run(coordinator, [stream], 1.0)
    clock.now += 5.0
    clock.step = 0.0
    before = loop.evaluations
    _run(coordinator, [stream], 5.0)
    loop.evaluations -= before
    coordinator.stop()
    return loop, coordinator


def test_a_live_backlog_burst_is_evaluated_once() -> None:
    """Five seconds of buffered live data arriving at once give one evaluation, not five."""
    loop, _ = _burst(simulated=False)
    assert loop.evaluations == 1


def test_the_same_burst_in_a_replay_keeps_every_data_tick() -> None:
    """A replay never commands, so a burst keeps its five data-time ticks."""
    loop, _ = _burst(simulated=True)
    assert loop.evaluations == 5


def test_a_coalesced_live_burst_is_logged_when_the_wall_clock_allows_the_next_tick() -> None:
    """When live delivery resumes, the skipped ticks are logged as coalesced."""
    clock = _Clock(step=1.0)
    coordinator, loop = _coordinator(clock)
    stream = _Stream("eeg:resume", 256.0)
    _run(coordinator, [stream], 1.0)
    clock.step = 0.0
    _run(coordinator, [stream], 5.0)
    clock.step = 1.0
    _run(coordinator, [stream], 0.1)
    coordinator.stop()
    coalesced = _events(coordinator, "eeg_ticks_coalesced")
    assert [e["skipped"] for e in coalesced] == [4]


def test_without_eeg_cardiac_packets_are_evaluated_as_before() -> None:
    """With no EEG stream, every packet is evaluated, as cardiac input always was."""
    coordinator, loop = _coordinator()
    for rr in (800.0, 820.0, 790.0, 810.0, 805.0):
        coordinator.on_data({"hr_rr_ms": rr})
    coordinator.stop()
    assert loop.evaluations == 5


MUSE = ("TP9", "AF7", "AF8", "TP10")
CROWN = ("CP3", "C3", "F5", "PO3", "PO4", "F6", "C4", "CP4")


def test_p2_two_fixed_montage_headsets_report_every_region_they_cover() -> None:
    """A Muse and a Crown together cover all five regions; each reports its channels."""
    coordinator, _ = _coordinator()
    muse = _Stream("eeg:muse", 256.0, channels=4, sites=MUSE)
    crown = _Stream("eeg:crown", 256.0, channels=8, sites=CROWN)
    _run(coordinator, [muse, crown], 2.0)
    combination = coordinator.eeg_combination()
    coordinator.stop()
    assert combination is not None
    regions = combination["regions"]
    assert {region: regions[region]["n_channels"] for region in regions} == {
        "frontal": 4,
        "central": 2,
        "temporal": 2,
        "parietal": 2,
        "occipital": 2,
    }
    assert regions["frontal"]["streams"] == ["stream:eeg:crown", "stream:eeg:muse"]
    by_stream = {c["stream"]: c for c in combination["contributors"]}
    assert by_stream["stream:eeg:muse"]["sites"] == list(MUSE)


def test_p2_a_headset_without_sites_is_counted_unknown_and_stays_in_the_global_estimate() -> None:
    """A user-wired headset has no sites: its channels count under unknown, not in any region."""
    coordinator, _ = _coordinator()
    muse = _Stream("eeg:muse", 256.0, channels=4, sites=MUSE)
    cyton = _Stream("eeg:cyton", 256.0, channels=8)
    _run(coordinator, [muse, cyton], 2.0)
    combination = coordinator.eeg_combination()
    coordinator.stop()
    assert combination is not None
    assert combination["regions"]["unknown"] == {"n_channels": 8, "streams": ["stream:eeg:cyton"]}
    assert {c["stream"]: c["weight"] for c in combination["contributors"]} == {
        "stream:eeg:muse": pytest.approx(4 / 12),
        "stream:eeg:cyton": pytest.approx(8 / 12),
    }


def test_p2_regions_are_telemetry_only_and_never_change_the_estimate() -> None:
    """The same headsets with and without sites give the same combined profile and focus."""
    results = []
    for sites in (MUSE, ()):
        coordinator, _ = _coordinator()
        _run(coordinator, [_Stream("eeg:muse", 256.0, channels=4, sites=sites)], 2.0)
        combination = coordinator.eeg_combination()
        coordinator.stop()
        assert combination is not None
        results.append((combination["combined"], combination["focus"]))
    assert results[0] == results[1]
