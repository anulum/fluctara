# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — One invalid channel among good ones
"""A channel that its sensor calls invalid switches off only itself.

The frame is refused when the loop needs that channel or when no valid channel is left. The
coordinator, its engines and the projection are the production ones.
"""

from __future__ import annotations

import math
from typing import Any

import pytest

from fluctara.biometrics.processing import BiometricsAnalyzer
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.contracts.frames import QualityAnnotation, QualitySeverity, SignalFrame
from fluctara.devices.frames import (
    SignalChannel,
    SignalFrameFactory,
    invalid_channels,
    signal_frame_to_device_data,
)
from fluctara.devices.sensor_projector import ChannelProjectionConfig, SensorProjectorBridge
from fluctara.evs.scorer import EVSScorer
from fluctara.scpn.bridge import CompiledKuramotoBridge
from fluctara.scpn.kuramoto_compiler import KuramotoProtocolCompiler
from tests.closedloop_clock_support import PacedClock

fluctara_engine = pytest.importorskip("fluctara_engine")

RATE = 256.0
STREAM = "eeg:bad-channel"
EEG = [SignalChannel(name, "eeg.potential", "uV") for name in ("F3", "F4", "O1")]
BEATS = SignalChannel("rr", "cardiac.rr_interval", "ms")


def _invalid(channel: int | None) -> QualityAnnotation:
    """Mark one channel, or the whole frame, as unusable."""
    return QualityAnnotation(
        code="electrode.off", severity=QualitySeverity.INVALID, channel_index=channel
    )


def _frame(
    *bad: int | None, sequence: int = 1, channels: list[SignalChannel] | None = None
) -> SignalFrame:
    """Build one second of a 10 Hz rhythm in which ``bad`` names the invalid channels."""
    channels = EEG if channels is None else channels
    wave = [20.0 * math.sin(2 * math.pi * 10.0 * i / RATE) for i in range(int(RATE))]
    factory = SignalFrameFactory(
        stream_id=STREAM,
        source_id=STREAM,
        source_kind="brainflow.eeg",
        channels=channels,
        sample_rate_hz=RATE,
        epoch_id="bad-channel-epoch",
        simulated=False,
    )
    return factory.build(
        [[800.0] * len(wave) if channel is BEATS else wave for channel in channels],
        ticks=sequence * 1_000_000_000,
        sequence=sequence,
        quality=[_invalid(channel) for channel in bad],
    )


def _session(**engines: Any) -> ClosedLoopCoordinator:
    """Start a session on the real analyser and a clock that paces the ticks."""
    coordinator = ClosedLoopCoordinator(monotonic=PacedClock())
    coordinator.configure(bio=BiometricsAnalyzer(), **engines)
    coordinator.start()
    return coordinator


def _channels_used(coordinator: ClosedLoopCoordinator) -> list[str]:
    """Return the channels behind the latest combined EEG estimate."""
    combination = coordinator.eeg_combination()
    assert combination is not None
    return [name for stream in combination["contributors"] for name in stream["channels"]]


def test_the_good_channels_go_on_and_the_bad_one_returns_with_a_clean_window() -> None:
    """The estimate leaves the bad channel out until its window holds valid samples only."""
    coordinator = _session()
    assert coordinator.ingest_sensor_frame(_frame(sequence=1))["admitted"]
    assert _channels_used(coordinator) == ["F3", "F4", "O1"]

    outcome = coordinator.ingest_sensor_frame(_frame(1, sequence=2))
    assert outcome["admitted"]
    assert [c["quality"] == 0.0 for c in outcome["projection"]["channels"]] == [False, True, False]
    assert _channels_used(coordinator) == ["F3", "O1"]

    assert coordinator.ingest_sensor_frame(_frame(sequence=3))["admitted"]
    assert _channels_used(coordinator) == ["F3", "F4", "O1"]


@pytest.mark.parametrize("bad", [(None,), (0, 1, 2), (1, 9)], ids=["frame", "all", "unknown"])
def test_a_fault_of_the_whole_frame_stops_the_loop(bad: tuple[int | None, ...]) -> None:
    """A mark without a known channel, or on every channel, leaves nothing to go on with."""
    outcome = _session().ingest_sensor_frame(_frame(*bad))
    assert not outcome["admitted"]
    assert outcome["reason"] == "untrusted:invalid_quality"


def test_the_channel_that_is_scored_stops_the_loop() -> None:
    """The scorer reads the first EEG channel, so only that one is needed by it."""
    coordinator = _session(evs=EVSScorer(sample_rate=RATE))
    assert coordinator.ingest_sensor_frame(_frame(2, sequence=1))["admitted"]
    assert not coordinator.ingest_sensor_frame(_frame(0, sequence=2))["admitted"]
    assert _session().ingest_sensor_frame(_frame(0))["admitted"]


def test_a_channel_bound_to_the_oscillator_model_stops_the_loop() -> None:
    """A channel is needed while it is bound, and is spare again once it is not."""
    coordinator = _session()
    bound = ChannelProjectionConfig(center_hz=10.0, kuramoto_obs_idx=0)
    coordinator.configure_sensor_channel(STREAM, 1, bound)
    assert coordinator.ingest_sensor_frame(_frame(2, sequence=1))["admitted"]
    assert not coordinator.ingest_sensor_frame(_frame(1, sequence=2))["admitted"]
    coordinator.configure_sensor_channel(STREAM, 1, ChannelProjectionConfig(center_hz=10.0))
    assert coordinator.ingest_sensor_frame(_frame(1, sequence=3))["admitted"]


def test_a_mixed_frame_names_the_eeg_channels_that_were_used() -> None:
    """The beat intervals come first, yet the estimate names the EEG channels behind it."""
    channels = [BEATS, *EEG]
    coordinator = _session()
    assert coordinator.ingest_sensor_frame(_frame(sequence=1, channels=channels))["admitted"]
    assert _channels_used(coordinator) == ["F3", "F4", "O1"]
    assert coordinator.ingest_sensor_frame(_frame(2, sequence=2, channels=channels))["admitted"]
    assert _channels_used(coordinator) == ["F3", "O1"]


@pytest.mark.parametrize("rust", [True, False], ids=["rust", "python"])
def test_invalid_samples_leave_no_trace_in_the_projection(rust: bool) -> None:
    """Whatever an unusable channel sent, the valid samples after it are judged alike."""
    later = []
    for sign in (1.0, -1.0):
        projector = SensorProjectorBridge(prefer_rust=rust)
        bad = _frame(1, sequence=1)
        bad.samples.values = [sign * value for value in bad.samples.values]
        assert projector.ingest_frame(bad)["channels"][1]["quality"] == 0.0
        good = projector.ingest_frame(_frame(sequence=2))["channels"][1]
        later.append((good["phase_rad"], good["amplitude"], good["quality"]))
    assert later[0] == later[1]
    assert later[0][2] > 0.5


@pytest.mark.parametrize("slot", [None, 1], ids=["unbound", "moved"])
def test_a_slot_that_no_channel_feeds_stops_driving_the_model(slot: int | None) -> None:
    """The last observation of a channel ends with its binding, not with the next session."""
    model = CompiledKuramotoBridge(KuramotoProtocolCompiler.compile(seed=11))
    coordinator = _session()
    coordinator.attach_kuramoto(model)
    bound = ChannelProjectionConfig(center_hz=10.0, kuramoto_obs_idx=0)
    coordinator.configure_sensor_channel(STREAM, 1, bound)
    coordinator.configure_sensor_channel(STREAM, 2, bound)
    assert coordinator.ingest_sensor_frame(_frame(sequence=1))["admitted"]
    assert model.snapshot()["active_observations"] == 1

    other = ChannelProjectionConfig(center_hz=10.0, kuramoto_obs_idx=slot)
    coordinator.configure_sensor_channel(STREAM, 1, other)
    assert model.snapshot()["active_observations"] == 1
    coordinator.configure_sensor_channel(STREAM, 2, other)
    assert model.snapshot()["active_observations"] == 0


def test_an_invalid_beat_interval_stops_the_loop() -> None:
    """The heart-rate variability of the session reads every beat interval."""
    channels = [BEATS, *EEG]
    coordinator = _session()
    assert coordinator.ingest_sensor_frame(_frame(1, sequence=1, channels=channels))["admitted"]
    assert not coordinator.ingest_sensor_frame(_frame(0, sequence=2, channels=channels))["admitted"]


def test_an_artefact_pipeline_needs_every_channel() -> None:
    """The pipeline cleans all channels together, so a bad one would spoil the others."""
    coordinator = _session()
    coordinator.attach_artifact_pipeline(fluctara_engine.RustArtifactPipeline(RATE, 3, imu_axes=0))
    assert coordinator.ingest_sensor_frame(_frame(sequence=1))["admitted"]
    assert not coordinator.ingest_sensor_frame(_frame(2, sequence=2))["admitted"]


def test_the_projection_keeps_the_place_of_a_bad_channel_without_its_values() -> None:
    """Consumers that are not judged by the coordinator get no invalid sample either."""
    frame = _frame(0, 2, channels=[BEATS, *EEG])
    assert invalid_channels(frame) == {0, 2}
    data = signal_frame_to_device_data(frame)
    assert [len(samples) for samples in data["eeg_channels"]] == [256, 0, 256]
    assert data["invalid_eeg_channels"] == [1]
    assert "hr_rr_ms" not in data and "rr_intervals_ms" not in data
    assert data["frame"]["quality"][0]["channel_index"] == 0

    clean = signal_frame_to_device_data(_frame(channels=[BEATS, *EEG]))
    assert "invalid_eeg_channels" not in clean
    assert clean["rr_intervals_ms"] == [800.0] * 256
