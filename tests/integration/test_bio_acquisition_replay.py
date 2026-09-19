# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Acquisition replay public-adapter regression
"""Prove exact synthetic EDF replay values and separate timeline/quality states."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from fluctara.contracts.frames import MissingSpan, SignalFrame, TimeRole
from fluctara.devices.acquisition import AcquisitionMonitor, AcquisitionState
from fluctara.devices.frames import signal_frame_channels
from fluctara.devices.neuro.replay_source import ReplayDevice
from fluctara.replay.edf import EdfReader
from tests.unit._edf_fixture import DIG, PHYS, write_edf

FIXTURE = Path("tests/fixtures/acquisition_replay_v1.json")
FIXTURE_SHA256 = "93b18326ab953d5276d4d90694e5dff3bf0a97dda9e052c1396853d2950428d4"


def test_versioned_dataset_replays_through_real_edf_adapter(tmp_path: Path) -> None:
    """A generated, explicitly non-human EDF follows the real reader and adapter."""

    fixture_bytes = FIXTURE.read_bytes()
    assert hashlib.sha256(fixture_bytes).hexdigest() == FIXTURE_SHA256
    dataset = json.loads(fixture_bytes)
    assert dataset["schema"] == "fluctara.acquisition-replay-fixture.v1"
    assert "no human recording" in dataset["origin"]
    gain = (PHYS[1] - PHYS[0]) / (DIG[1] - DIG[0])
    physical = [
        np.asarray([PHYS[0] + (value - DIG[0]) * gain for value in channel["digital_samples"]])
        for channel in dataset["channels"]
    ]
    path = write_edf(
        tmp_path / "synthetic.edf",
        physical,
        [dataset["sample_rate_hz"]] * len(physical),
        n_records=1,
        labels=[channel["label"] for channel in dataset["channels"]],
    )
    with EdfReader(path) as reader:
        for index, channel in enumerate(dataset["channels"]):
            assert reader.read_digital(index).tolist() == channel["digital_samples"]
        adapter = ReplayDevice(reader, batch_seconds=dataset["batch_seconds"])
        frames: list[SignalFrame] = []
        assert adapter.drain(frames.append) == 2

    assert [frame.time.sequence for frame in frames] == dataset["expected_frame_sequences"]
    assert [frame.time.ticks for frame in frames] == dataset["expected_source_ticks_ns"]
    assert [[channel.unit_ucum for channel in frame.channels] for frame in frames] == [
        ["uV", "uV"],
        ["uV", "uV"],
    ]
    assert [signal_frame_channels(frame) for frame in frames] == [
        [values[:4].tolist() for values in physical],
        [values[4:].tolist() for values in physical],
    ]

    monitor = AcquisitionMonitor(max_streams=2)
    observations = [
        monitor.observe(
            frame,
            stream_key="test-replay-1",
            arrival_ns=10_000_000_000 + index * 500_000_000,
            arrival_epoch_id="test-host-epoch",
            retention_policy_ref="test.ephemeral.v1",
        )
        for index, frame in enumerate(frames)
    ]
    assert [item.state for item in observations] == [
        AcquisitionState.CONTIGUOUS,
        AcquisitionState.CONTIGUOUS,
    ]
    assert all(item.acquisition_time is None for item in observations)
    assert all(
        item.source_time is not None and item.source_time.role is TimeRole.SYNTHETIC_SIMULATION
        for item in observations
    )
    assert [item.arrival_time.ticks_ns for item in observations] == [10_000_000_000, 10_500_000_000]
    assert all(item.retention_policy_ref == "test.ephemeral.v1" for item in observations)


def test_replay_anomalies_do_not_become_physiological_changes(tmp_path: Path) -> None:
    """Duplicate, reordering, missingness and malformed payloads have distinct states."""

    dataset = json.loads(FIXTURE.read_text(encoding="utf-8"))
    path = write_edf(
        tmp_path / "synthetic.edf",
        [np.linspace(-100.0, 100.0, 8), np.linspace(100.0, -100.0, 8)],
        [dataset["sample_rate_hz"]] * 2,
        n_records=1,
    )
    with EdfReader(path) as reader:
        frames: list[SignalFrame] = []
        ReplayDevice(reader, batch_seconds=0.5).drain(frames.append)
    first, second = frames
    monitor = AcquisitionMonitor(max_streams=2)

    def inspect(frame: object, index: int) -> AcquisitionState:
        return monitor.observe(
            frame,
            stream_key="replay",
            arrival_ns=20_000_000_000 + index,
            arrival_epoch_id="host",
            retention_policy_ref=None,
        ).state

    assert inspect(first, 0) is AcquisitionState.CONTIGUOUS
    assert inspect(first, 1) is AcquisitionState.DUPLICATE
    assert inspect(second, 2) is AcquisitionState.CONTIGUOUS
    assert inspect(first, 3) is AcquisitionState.OUT_OF_ORDER
    gap = second.model_copy(
        update={
            "frame_id": "replay:edf:4",
            "time": second.time.model_copy(update={"sequence": 4, "ticks": 1_500_000_000}),
        }
    )
    assert inspect(gap, 4) is AcquisitionState.SEQUENCE_GAP
    explicit = gap.model_copy(update={"missing": [MissingSpan(offset=0, length=1, reason="drop")]})
    assert inspect(explicit, 5) is AcquisitionState.DUPLICATE_CONFLICT
    malformed = second.model_dump(mode="json", by_alias=True)
    malformed["samples"]["values"][0] = "not-a-sample"
    assert inspect(malformed, 6) is AcquisitionState.INVALID_FRAME
