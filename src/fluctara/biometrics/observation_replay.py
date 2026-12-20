# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded synthetic acquisition observation replay
"""Project a fixed non-human EDF through the real replay and quality adapters.

The source is 8 Hz; this path renders raw samples/continuity only. Its Nyquist
frequency cannot support ordinary EEG band analysis. No personal frame is kept.
"""

from __future__ import annotations

import hashlib
import time
import uuid
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from fluctara.devices.acquisition import AcquisitionMonitor
from fluctara.devices.frames import signal_frame_channels
from fluctara.devices.neuro.replay_source import ReplayDevice
from fluctara.replay.edf import EdfReader

SOURCE_PATH = Path(__file__).parent / "data/synthetic_observation_v1.edf"
SOURCE_SHA256 = "f10df1cdc2db8c38327263f7040edac8e49dca6dd2cbbdd319947ca11043ba6d"
MAX_REPLAY_FRAMES = 16
MAX_REPLAY_CHANNELS = 8
MAX_REPLAY_SAMPLES = 512


class _Projection(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReplayChannel(_Projection):
    """One exact source channel and its declared UCUM unit."""

    channel_id: str
    unit_ucum: str


class ReplayFrame(_Projection):
    """One bounded adapter frame with raw samples and separate quality state."""

    sequence: int
    source_ticks_ns: int
    source_epoch_id: str
    arrival_ticks_ns: int
    arrival_epoch_id: str
    state: str
    quality_codes: list[str]
    missing_spans: list[tuple[int, int]]
    values: list[list[float]]


class ObservationReplay(_Projection):
    """Explicitly synthetic read-only observation, never a live measurement."""

    schema_version: Literal["fluctara.observation-replay.v1"] = Field(alias="schema")
    source_kind: Literal["synthetic_edf"] = "synthetic_edf"
    source_digest: str
    source_licence: str
    sample_rate_hz: int
    acquisition_time_status: Literal["unavailable"] = "unavailable"
    retention: Literal["none"] = "none"
    freshness: Literal["replayed_on_request"] = "replayed_on_request"
    source_uncertainty_ns: int
    arrival_uncertainty: Literal["unmeasured"] = "unmeasured"
    channels: list[ReplayChannel]
    frames: list[ReplayFrame]


def replay_observation_fixture() -> ObservationReplay:
    """Read the sealed fixture asset and assess each real adapter frame.

    Returns
    -------
    ObservationReplay
        Replayed observation and its resulting state.

    Raises
    ------
    RuntimeError
        If the packaged asset changed, exceeded its exact limits, or lost its
        synthetic source/time provenance. The route fails closed with 503.
    """
    source = SOURCE_PATH.read_bytes()
    digest = hashlib.sha256(source).hexdigest()
    if digest != SOURCE_SHA256:
        raise RuntimeError("observation replay asset digest mismatch")
    with EdfReader(SOURCE_PATH) as reader:
        if reader.n_signals > MAX_REPLAY_CHANNELS:
            raise RuntimeError("observation replay channel capacity exceeded")
        adapter = ReplayDevice(reader, batch_seconds=0.5)
        if adapter.batch_count > MAX_REPLAY_FRAMES or reader.n_samples(0) > MAX_REPLAY_SAMPLES:
            raise RuntimeError("observation replay frame capacity exceeded")
        if adapter.sample_rate != 8.0:
            raise RuntimeError("observation replay sample rate changed")
        monitor = AcquisitionMonitor(max_streams=1)
        arrival_epoch = f"replay-{uuid.uuid4().hex}"
        frames: list[ReplayFrame] = []
        channels: list[ReplayChannel] = []

        def receive(frame: object) -> None:
            """Observe one canonical frame at this receiving boundary."""
            from fluctara.contracts.frames import SignalFrame

            if not isinstance(frame, SignalFrame):
                raise RuntimeError("replay adapter emitted a noncanonical frame")
            assessment = monitor.observe(
                frame,
                stream_key="synthetic-observation-v1",
                arrival_ns=time.monotonic_ns(),
                arrival_epoch_id=arrival_epoch,
                retention_policy_ref=None,
            )
            if (
                assessment.source_simulated is not True
                or assessment.acquisition_time is not None
                or assessment.source_time is None
                or assessment.sequence is None
            ):
                raise RuntimeError("replay lost synthetic acquisition provenance")
            if not channels:
                channels.extend(
                    ReplayChannel(channel_id=channel.channel_id, unit_ucum=channel.unit_ucum)
                    for channel in assessment.channels
                )
            frames.append(
                ReplayFrame(
                    sequence=assessment.sequence,
                    source_ticks_ns=assessment.source_time.ticks,
                    source_epoch_id=assessment.source_time.epoch_id,
                    arrival_ticks_ns=assessment.arrival_time.ticks_ns,
                    arrival_epoch_id=assessment.arrival_time.epoch_id,
                    state=assessment.state.value,
                    quality_codes=[item.code for item in assessment.quality],
                    missing_spans=[(item.offset, item.length) for item in assessment.missing],
                    values=signal_frame_channels(frame),
                )
            )

        count = adapter.drain(receive)
        if count != 2 or len(channels) != 2 or len(frames) != 2:
            raise RuntimeError("observation replay shape changed")
    return ObservationReplay(
        schema="fluctara.observation-replay.v1",
        source_digest=f"sha256:{digest}",
        source_licence="AGPL-3.0-or-later; commercial licence available from the FLUCTARA owner",
        sample_rate_hz=8,
        source_uncertainty_ns=0,
        channels=channels,
        frames=frames,
    )


__all__ = ["ObservationReplay", "replay_observation_fixture"]
