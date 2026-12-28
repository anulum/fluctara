# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL inlet
"""Exercise inlet selection, disconnection and channel order with local LSL outlets."""

from __future__ import annotations

import time
from queue import Queue
from uuid import uuid4

import pylsl
import pytest

from fluctara.contracts.frames import SignalFrame
from fluctara.devices.errors import STREAM_LOST_STALLED
from fluctara.devices.frames import SignalChannel, SignalFrameFactory, signal_frame_channels
from fluctara.devices.neuro.lsl_adapter import LslAdapter
from fluctara.devices.neuro.lsl_frames import build_lsl_chunk_frame
from fluctara.devices.neuro.lsl_xml import (
    LSL_UNIT_NOT_DECLARED_QUALITY_CODE,
    LSL_XML_FALLBACK_QUALITY_CODE,
    extract_lsl_stream_metadata,
)

WAIT_S = 120.0


def _outlet(
    kind: str = "EEG", *, rate: float = 256.0, channels: int = 2, chunk_size: int = 0
) -> tuple[pylsl.StreamOutlet, str]:
    """Publish a distinct source so a concurrent test can never supply its readings."""
    name = f"inlet-{uuid4().hex}"
    info = pylsl.StreamInfo(name, kind, channels, rate, "float32", name)
    return pylsl.StreamOutlet(info, chunk_size=chunk_size), name


class TestConnect:
    """Check what the inlet selected from actual discovery results."""

    def test_resolves_and_opens_inlet(self) -> None:
        """Without a name, the requested type selects the source and its advertised rate."""
        kind = f"test-{uuid4().hex}"
        outlet, name = _outlet(kind)
        adapter = LslAdapter(stream_type=kind, resolve_timeout=WAIT_S)
        try:
            adapter.connect()
            assert adapter.is_connected
            assert adapter.sample_rate == 256.0
            assert adapter.stream_id == f"lsl:{name}"
            assert adapter.metadata is not None
            assert adapter.metadata.source_id == outlet.get_info().source_id()
        finally:
            adapter.disconnect()

    def test_filters_by_name(self) -> None:
        """The other inlet has the same type but a different name and sample rate."""
        other, _ = _outlet(rate=128.0)
        selected, name = _outlet()
        adapter = LslAdapter(name=name, resolve_timeout=WAIT_S)
        try:
            adapter.connect()
            assert adapter.is_connected
            assert adapter.metadata is not None
            assert adapter.metadata.name == name
            assert adapter.sample_rate == selected.get_info().nominal_srate()
            assert adapter.sample_rate != other.get_info().nominal_srate()
        finally:
            adapter.disconnect()

    @pytest.mark.parametrize("mismatch", ["name", "type"])
    def test_refuses_unmatched_source(self, mismatch: str) -> None:
        """Neither a matching name nor a matching type can override the other filter."""
        outlet, name = _outlet()
        adapter = LslAdapter(
            name=f"{name}-absent" if mismatch == "name" else name,
            stream_type="ECG" if mismatch == "type" else "EEG",
        )
        try:
            with pytest.raises(RuntimeError, match="no LSL stream found"):
                adapter.connect()
            assert not adapter.is_connected
            assert not outlet.have_consumers()
        finally:
            adapter.disconnect()


class TestLifecycle:
    """Observe the connection from both sides of the native transport."""

    def test_disconnect_closes_inlet(self) -> None:
        """The outlet loses its consumer when the receiving adapter disconnects."""
        outlet, name = _outlet()
        adapter = LslAdapter(name=name, resolve_timeout=WAIT_S, stall_timeout=WAIT_S)
        frames: list[SignalFrame] = []
        try:
            adapter.connect()
            adapter.start_stream(frames.append)
            assert outlet.wait_for_consumers(WAIT_S)
        finally:
            adapter.disconnect()
        assert not adapter.is_connected
        assert not adapter.is_streaming
        deadline = time.monotonic() + WAIT_S
        while outlet.have_consumers() and time.monotonic() < deadline:
            outlet.push_sample([0.0, 0.0])
            time.sleep(0.05)
        assert not outlet.have_consumers()
        assert frames == []

    def test_disconnect_without_connect_is_safe(self) -> None:
        """Disconnecting a new inlet leaves the adapter disconnected."""
        adapter = LslAdapter()
        adapter.disconnect()
        assert not adapter.is_connected

    def test_start_stream_requires_connect(self) -> None:
        """A receiver cannot subscribe to an unopened inlet."""
        frames: list[SignalFrame] = []
        adapter = LslAdapter()
        with pytest.raises(RuntimeError, match="Not connected"):
            adapter.start_stream(frames.append)
        assert not adapter.is_streaming
        assert frames == []


class TestStreaming:
    """Read actual chunks through the public frame callback."""

    @pytest.mark.parametrize(
        ("samples", "expected"),
        [
            ([[1.0, 2.0], [3.0, 4.0]], [[1.0, 3.0], [2.0, 4.0]]),
            ([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]], [[1.0, 4.0], [2.0, 5.0], [3.0, 6.0]]),
            ([[7.0, 8.0]], [[7.0], [8.0]]),
        ],
    )
    def test_emits_channel_major_packets(
        self, samples: list[list[float]], expected: list[list[float]]
    ) -> None:
        """A non-finite timestamp leaves every transposed sample intact and warns the reader."""
        outlet, name = _outlet(rate=128.0, channels=len(expected), chunk_size=len(samples))
        adapter = LslAdapter(name=name, resolve_timeout=WAIT_S, stall_timeout=WAIT_S)
        frames: Queue[SignalFrame] = Queue()
        try:
            adapter.connect()
            adapter.start_stream(frames.put)
            assert outlet.wait_for_consumers(WAIT_S)
            outlet.push_chunk(samples, timestamp=float("nan"))
            frame = frames.get(timeout=WAIT_S)
            adapter.stop_stream()
            assert not adapter.is_streaming
            assert signal_frame_channels(frame) == expected
            assert frame.sampling_rate.numerator_hz == 128
            assert frame.quality[0].code == "lsl_source_clock_unverified"
            assert not frame.source.simulated
            assert adapter.samples_received == len(samples)
            assert frames.empty()
        finally:
            adapter.disconnect()

    def test_skips_empty_chunks(self) -> None:
        """An inlet that receives nothing must report a stall without inventing samples."""
        outlet, name = _outlet()
        adapter = LslAdapter(name=name, resolve_timeout=WAIT_S)
        frames: list[SignalFrame] = []
        loss: Queue[str] = Queue()
        try:
            adapter.connect()
            adapter.start_stream(frames.append, loss.put)
            assert outlet.wait_for_consumers(WAIT_S)
            assert loss.get(timeout=WAIT_S) == STREAM_LOST_STALLED
            assert not adapter.is_streaming
            assert not adapter.is_connected
            assert frames == []
            assert adapter.samples_received == 0
        finally:
            adapter.disconnect()
        assert loss.empty()


def test_recording_without_source_metadata_uses_the_declared_channel_count() -> None:
    """A recording with neither XML nor timestamps keeps its values and both warnings."""
    descriptor = extract_lsl_stream_metadata(
        None,
        fallback_name="recording",
        fallback_type="EEG",
        fallback_source_id="file",
        nominal_srate=128.0,
        channel_count=2,
    )
    assert descriptor.model == "recording"
    assert len(descriptor.channels) == 2
    factory = SignalFrameFactory(
        stream_id="lsl:recording",
        source_id="file",
        source_kind="lsl.eeg",
        channels=[
            SignalChannel(c.channel_id, c.measure_id, c.unit_ucum) for c in descriptor.channels
        ],
        sample_rate_hz=128.0,
        epoch_id="recording",
        simulated=True,
    )
    frame = build_lsl_chunk_frame(
        factory,
        [[1.0], [2.0]],
        descriptor.channels,
        [],
        sequence=1,
        arrival_mono_ns=10,
        clock_state=None,
    )
    assert signal_frame_channels(frame) == [[1.0], [2.0]]
    assert [(q.channel_index, q.code) for q in frame.quality] == [
        (None, "lsl_source_clock_unverified"),
        (0, LSL_UNIT_NOT_DECLARED_QUALITY_CODE),
        (1, LSL_UNIT_NOT_DECLARED_QUALITY_CODE),
    ]


def test_incomplete_descriptor_keeps_both_channels_unscaled() -> None:
    """A missing source ID and partial channel list keep default units and warn the user."""
    name = f"partial-{uuid4().hex}"
    info = pylsl.StreamInfo(name, "EEG", 2, 128.0, "float32", "")
    first = info.desc().append_child("channels").append_child("channel")
    first.append_child_value("label", "fp1")
    first.append_child_value("unit", "mV")
    outlet = pylsl.StreamOutlet(info)
    adapter = LslAdapter(name=name, resolve_timeout=WAIT_S, stall_timeout=WAIT_S)
    frames: Queue[SignalFrame] = Queue()
    try:
        adapter.connect()
        adapter.start_stream(frames.put)
        assert outlet.wait_for_consumers(WAIT_S)
        outlet.push_sample([12.0, 18.0])
        frame = frames.get(timeout=WAIT_S)
        assert frame.source.source_id == adapter.stream_id
        assert [c.channel_id for c in frame.channels] == ["lsl.channel.0", "lsl.channel.1"]
        assert signal_frame_channels(frame) == [[12.0], [18.0]]
        assert frame.quality[0].code == LSL_XML_FALLBACK_QUALITY_CODE
        assert [
            (q.channel_index, q.code) for q in frame.quality if q.channel_index is not None
        ] == [
            (0, LSL_UNIT_NOT_DECLARED_QUALITY_CODE),
            (1, LSL_UNIT_NOT_DECLARED_QUALITY_CODE),
        ]
    finally:
        adapter.disconnect()
