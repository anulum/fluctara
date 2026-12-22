# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — closed-loop sessions whose inputs change while they run
"""Lost channels, unknown sites, rateless scorers and a stop that meets a packet.

The coordinator, the analyser, the scorer and the state mirror are the production ones. Where
a case needs an exact moment, it uses a public attachment point: an artefact stage, a rule
engine or a mirror that acts at that moment and then does its normal work.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from fluctara.biometrics.processing import BiometricsAnalyzer
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.state_mirror import ClosedLoopStateMirror, MirrorPublishResult
from fluctara.contracts.frames import SignalFrame
from fluctara.devices.frames import (
    SignalChannel,
    SignalFrameFactory,
    signal_frame_to_device_data,
)
from fluctara.evs.scorer import EVSScorer
from tests.closedloop_clock_support import PacedClock

RATE = 256.0
ACCOUNT = "edge-session"


def _wave(channels: int, samples: int = 256) -> list[list[float]]:
    """Return a 10 Hz rhythm with a 20 Hz part on every channel, in microvolts."""
    return [
        [
            20.0 * math.sin(2 * math.pi * 10.0 * i / RATE + channel)
            + 3.0 * math.sin(2 * math.pi * 20.0 * i / RATE)
            for i in range(samples)
        ]
        for channel in range(channels)
    ]


def _frame(names: list[str], sites: list[str | None], sequence: int = 1) -> SignalFrame:
    """Build one second of EEG with the given channel names and body sites."""
    factory = SignalFrameFactory(
        stream_id="eeg:edge",
        source_id="eeg:edge",
        source_kind="brainflow.eeg",
        channels=[
            SignalChannel(name, "eeg.potential", "uV", body_site=site)
            for name, site in zip(names, sites, strict=True)
        ],
        sample_rate_hz=RATE,
        epoch_id="edge-epoch",
        simulated=False,
    )
    return factory.build(_wave(len(names)), ticks=sequence * 1_000_000_000, sequence=sequence)


def _session(**engines: Any) -> ClosedLoopCoordinator:
    """Start a session on the real analyser and a clock that paces the ticks."""
    coordinator = ClosedLoopCoordinator(monotonic=PacedClock())
    coordinator.configure(bio=BiometricsAnalyzer(), **engines)
    coordinator.start()
    return coordinator


def _contributor(coordinator: ClosedLoopCoordinator) -> dict[str, Any]:
    """Return the only stream of the latest combined estimate."""
    combination = coordinator.eeg_combination()
    assert combination is not None
    (contributor,) = combination["contributors"]
    return dict(contributor)


def test_a_site_that_is_no_electrode_falls_back_to_the_channel_name() -> None:
    """A band worn on the head reports its body site, but its channel is named after 10-10."""
    coordinator = _session()
    packet = signal_frame_to_device_data(_frame(["F3", "aux"], ["wrist.left", "O2"]))
    coordinator.on_data(packet)
    assert _contributor(coordinator)["sites"] == ["F3", "O2"]


def test_a_headset_that_loses_channels_keeps_the_names_of_its_windows() -> None:
    """The windows of the lost channels stay full, so their names must not move or vanish."""
    coordinator = _session()
    names = ["F3", "F4", "O1", "O2"]
    packet = signal_frame_to_device_data(_frame(names, [None] * 4))
    coordinator.on_data(packet)
    shorter = signal_frame_to_device_data(_frame(names[:2], [None] * 2, sequence=2))
    coordinator.on_data(shorter)
    assert _contributor(coordinator)["channels"] == names


class _RatelessScorer:
    """A caller's scorer that reads samples as they come and reports no rate."""

    target_hz: float | None = None

    def __init__(self) -> None:
        """Read through the real scorer at its default rate."""
        self._scorer = EVSScorer()
        self.read = 0

    def add_sample(self, voltage: float) -> Mapping[str, Any] | None:
        """Count one sample and score it."""
        self.read += 1
        return self._scorer.add_sample(voltage)

    def set_target(self, frequency_hz: float) -> None:
        """Take the session's target frequency."""
        self.target_hz = frequency_hz
        self._scorer.set_target(frequency_hz)


def test_a_second_stream_without_any_rate_is_not_scored() -> None:
    """Neither the packet nor the scorer states a rate, so the second window has no scale."""
    scorer = _RatelessScorer()
    coordinator = _session(evs=scorer)
    coordinator.on_data({"stream_id": "first", "eeg_channels": _wave(1, 16)})
    coordinator.on_data({"stream_id": "second", "eeg_channels": _wave(1, 16)})
    assert scorer.read == 16
    assert [stream["stream"] for stream in coordinator.evs_streams()] == ["stream:first"]


class _StopsTheSession:
    """An artefact stage during whose work the operator stops the session."""

    def __init__(self, coordinator: ClosedLoopCoordinator, mirror: ClosedLoopStateMirror) -> None:
        """Remember the session to stop and where its state is stored."""
        self._coordinator = coordinator
        self._mirror = mirror
        self.stopped_at = 0

    def process_block(
        self, eeg_channels: list[list[float]], imu_channels: object = None
    ) -> tuple[list[list[float]], dict[str, Any]]:
        """Stop the session, note the stored revision, then return the block as clean."""
        self._coordinator.stop()
        stored = self._mirror.load(ACCOUNT)
        assert stored is not None
        self.stopped_at = stored.revision
        return eeg_channels, {"block_vetoed": False}

    def reset(self) -> None:
        """Keep no state between blocks."""


def test_a_stop_during_a_packet_is_not_overwritten_by_its_snapshot(tmp_path: Path) -> None:
    """The packet that met the stop publishes nothing: the stop stays the newest revision."""
    with closing(ClosedLoopStateMirror(tmp_path / "stop.db")) as mirror:
        coordinator = ClosedLoopCoordinator(monotonic=PacedClock())
        coordinator.attach_state_mirror(mirror, ACCOUNT)
        coordinator.configure(bio=BiometricsAnalyzer())
        stage = _StopsTheSession(coordinator, mirror)
        coordinator.attach_artifact_pipeline(lambda _rate: stage)
        coordinator.start()
        running = mirror.load(ACCOUNT)
        assert running is not None and running.status["running"] is True

        outcome = coordinator.ingest_sensor_frame(_frame(["F3"], [None]))

        assert (outcome["admitted"], outcome["event"]) == (True, None)
        stopped = mirror.load(ACCOUNT)
        assert stopped is not None and stopped.status["running"] is False
        assert stopped.revision == stage.stopped_at > running.revision


class _SwitchesProtocol:
    """A rule engine that asks for another protocol and leaves the beat alone."""

    def evaluate_rules(self, _metrics: list[float], _time_s: float) -> list[dict[str, Any]]:
        """Ask for the same switch at every tick."""
        return [{"action": "switch_protocol", "protocol_id": "smr-14"}]


def test_a_mirrored_decision_without_a_new_beat_keeps_the_target(tmp_path: Path) -> None:
    """The event is committed and kept; the target and its adjustment count stay as they were."""
    with closing(ClosedLoopStateMirror(tmp_path / "switch.db")) as mirror:
        coordinator = ClosedLoopCoordinator(monotonic=PacedClock())
        coordinator.attach_state_mirror(mirror, ACCOUNT)
        coordinator.configure(bio=BiometricsAnalyzer(), loop_engine=_SwitchesProtocol())
        coordinator.start()
        before = coordinator.status()

        event = coordinator.on_data({"hr_rr_ms": 800.0})

        assert event is not None and event["action"] == "switch_protocol:smr-14"
        after = coordinator.status()
        for field in ("target_frequency", "frequency_adjustment_count"):
            assert after[field] == before[field]
        stored = mirror.load(ACCOUNT)
        assert stored is not None
        assert [entry["action"] for entry in stored.history] == ["switch_protocol:smr-14"]


class _MeetsAnotherWriter(ClosedLoopStateMirror):
    """The real mirror, with one step of another process right after a commit."""

    then: Callable[[], None] | None = None

    def publish(self, *args: Any, **kwargs: Any) -> MirrorPublishResult:
        """Commit as always, then let the other writer act once."""
        outcome = super().publish(*args, **kwargs)
        step, self.then = self.then, None
        if step is not None:
            step()
        return outcome


def test_a_publication_that_was_overtaken_does_not_move_the_revision_back(tmp_path: Path) -> None:
    """A second packet publishes while the first one's result is on its way back."""
    with closing(_MeetsAnotherWriter(tmp_path / "overtaken.db")) as mirror:
        coordinator = ClosedLoopCoordinator(monotonic=PacedClock())
        coordinator.attach_state_mirror(mirror, ACCOUNT)
        coordinator.configure(bio=BiometricsAnalyzer())

        def second_packet() -> None:
            """Ingest the next frame of the same session."""
            coordinator.ingest_sensor_frame(_frame(["F3"], [None], sequence=2))

        mirror.then = second_packet
        coordinator.ingest_sensor_frame(_frame(["F3"], [None], sequence=1))

        newest = mirror.load(ACCOUNT)
        assert newest is not None
        coordinator.ingest_sensor_frame(_frame(["F3"], [None], sequence=3))
        third = mirror.load(ACCOUNT)
        assert third is not None and third.revision == newest.revision + 1


@pytest.mark.parametrize("rate", [None, 0.0])
def test_unscored_packets_leave_the_attached_scorer_empty(rate: float | None) -> None:
    """A packet that declares an unusable rate is never read, one without a rate is."""
    scorer = EVSScorer()
    coordinator = _session(evs=scorer)
    packet: dict[str, Any] = {"stream_id": "only", "eeg_channels": _wave(1, 16)}
    coordinator.on_data(packet if rate is None else {**packet, "sample_rate": rate})
    assert scorer.samples_added == (16 if rate is None else 0)
