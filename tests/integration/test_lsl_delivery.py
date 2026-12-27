# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL inlet delivery and withdrawal
"""An inlet that is stopped inside a callback must leave the remaining data alone."""

from __future__ import annotations

import threading
from queue import Queue
from uuid import uuid4

import pylsl
import pytest

from fluctara.contracts.frames import EventFrame, SignalFrame
from fluctara.devices.errors import STREAM_LOST_TRANSPORT_ERROR
from fluctara.devices.frames import signal_frame_channels
from fluctara.devices.neuro.lsl_adapter import LslAdapter
from fluctara.devices.neuro.lsl_frames import LslChunkClockState
from fluctara.devices.neuro.lsl_markers import LslMarkersAdapter


@pytest.mark.parametrize("operation", ["stop", "restart", "replace"])
def test_stop_from_raw_chunk_retires_the_frame_receiver(operation: str) -> None:
    """A replacement receives only the next data, even on the same connected inlet."""
    name = f"raw-{uuid4().hex}"
    info = pylsl.StreamInfo(name, "EEG", 2, 128.0, "float32", name)
    outlet = pylsl.StreamOutlet(info, chunk_size=2)
    adapter = LslAdapter(name=name, stall_timeout=120)
    workers: Queue[threading.Thread] = Queue()
    raw: list[list[list[float]]] = []
    original: list[SignalFrame] = []
    replacement: Queue[SignalFrame] = Queue()

    def stop(
        channels: list[list[float]],
        timestamps: list[float],
        clock: LslChunkClockState | None,
        arrival_ns: int,
    ) -> None:
        """Withdraw before the adapter publishes the projected frame."""
        raw.append(channels)
        if operation != "replace":
            adapter.stop_stream()
        if operation != "stop":
            adapter.start_stream(replacement.put)
        workers.put(threading.current_thread())

    try:
        adapter.connect()
        adapter.start_stream(original.append, on_chunk=stop)
        assert outlet.wait_for_consumers(120)
        outlet.push_chunk([[1.0, 2.0], [3.0, 4.0]])
        first_worker = workers.get(timeout=120)
        first_worker.join(timeout=120)
        assert not first_worker.is_alive()
        assert raw == [[[1.0, 3.0], [2.0, 4.0]]]
        assert original == []
        assert adapter.is_connected
        assert adapter.is_streaming is (operation != "stop")
        assert adapter.samples_received == 2
        if operation != "stop":
            outlet.push_chunk([[5.0, 6.0], [7.0, 8.0]])
            frame = replacement.get(timeout=120)
            assert signal_frame_channels(frame) == [[5.0, 7.0], [6.0, 8.0]]
            assert frame.time.sequence == 1
            assert adapter.samples_received == 4
    finally:
        adapter.disconnect()
    assert not adapter.is_streaming
    assert not adapter.is_connected
    assert original == []
    assert replacement.empty()


@pytest.mark.parametrize("operation", ["stop", "restart", "replace"])
def test_marker_withdrawal_discards_the_rest_of_the_chunk(operation: str) -> None:
    """Later markers from the old batch belong to neither subscription."""
    name = f"events-{uuid4().hex}"
    info = pylsl.StreamInfo(name, "Markers", 1, 0.0, "string", name)
    outlet = pylsl.StreamOutlet(info, chunk_size=3)
    adapter = LslMarkersAdapter(name=name)
    first: list[EventFrame] = []
    workers: Queue[threading.Thread] = Queue()
    replacement: Queue[EventFrame] = Queue()

    def stop(event: EventFrame) -> None:
        """Stop at the first marker and optionally subscribe again on this thread."""
        first.append(event)
        if operation != "replace":
            adapter.stop_stream()
        if operation != "stop":
            adapter.start_stream(replacement.put)
        workers.put(threading.current_thread())

    try:
        adapter.connect()
        adapter.start_stream(stop)
        assert outlet.wait_for_consumers(120)
        outlet.push_chunk([["first"], ["second"], ["third"]])
        first_worker = workers.get(timeout=120)
        first_worker.join(timeout=120)
        assert not first_worker.is_alive()
        assert [event.fields["marker"].value for event in first] == ["first"]
        assert adapter.events_received == 1
        assert adapter.is_connected
        assert adapter.is_streaming is (operation != "stop")
        if operation != "stop":
            outlet.push_chunk([["new"], ["next"], ["end"]])
            events = [replacement.get(timeout=120) for _ in range(3)]
            assert [event.fields["marker"].value for event in events] == ["new", "next", "end"]
            assert adapter.events_received == 4
    finally:
        adapter.disconnect()
    assert len(first) == 1
    assert replacement.empty()
    assert not adapter.is_streaming
    assert not adapter.is_connected


@pytest.mark.parametrize("kind", ["EEG", "Markers"])
def test_lost_outlet_notifies_once_after_retiring_the_receiver(kind: str) -> None:
    """A vanished outlet is observable from the loss handler, which can safely stop the inlet."""
    name = f"lost-{uuid4().hex}"
    marker = kind == "Markers"
    info = pylsl.StreamInfo(
        name, kind, 1, 0.0 if marker else 128.0, "string" if marker else "float32", name
    )
    outlet = pylsl.StreamOutlet(info)
    adapter = LslMarkersAdapter(name=name) if marker else LslAdapter(name=name, stall_timeout=120)
    received: Queue[SignalFrame | EventFrame] = Queue()
    lost: Queue[tuple[str, bool, bool]] = Queue()

    def stop_on_loss(reason: str) -> None:
        """Record both states before asking the polling thread to stop itself."""
        state = reason, adapter.is_connected, adapter.is_streaming
        adapter.stop_stream()
        lost.put(state)

    try:
        adapter.connect()
        adapter.start_stream(received.put, stop_on_loss)
        assert outlet.wait_for_consumers(120)
        outlet.push_sample(["ready"] if marker else [1.0])
        frame = received.get(timeout=120)
        assert frame.stream_id == adapter.stream_id
        del outlet
        assert lost.get(timeout=120) == (STREAM_LOST_TRANSPORT_ERROR, False, False)
        assert adapter.lost_reason == STREAM_LOST_TRANSPORT_ERROR
    finally:
        adapter.disconnect()
    assert received.empty()
    assert lost.empty()


def test_marker_receiver_needs_an_open_inlet() -> None:
    """Starting a marker receiver before discovery must leave the adapter idle."""
    adapter = LslMarkersAdapter()
    events: list[EventFrame] = []
    with pytest.raises(RuntimeError, match="Not connected"):
        adapter.start_stream(events.append)
    assert not adapter.is_streaming
    assert events == []


def test_replacement_from_another_thread_while_raw_receiver_is_busy() -> None:
    """A pending chunk cannot follow its receiver across a change on the caller thread."""
    name = f"handoff-{uuid4().hex}"
    info = pylsl.StreamInfo(name, "EEG", 1, 128.0, "float32", name)
    outlet = pylsl.StreamOutlet(info)
    adapter = LslAdapter(name=name, stall_timeout=120)
    entered = threading.Event()
    release = threading.Event()
    original: list[SignalFrame] = []
    current: Queue[SignalFrame] = Queue()

    def hold(
        channels: list[list[float]],
        timestamps: list[float],
        clock: LslChunkClockState | None,
        arrival_ns: int,
    ) -> None:
        """Let the test change the subscription between receipt and delivery."""
        entered.set()
        assert release.wait(120)

    try:
        adapter.connect()
        adapter.start_stream(original.append, on_chunk=hold)
        assert outlet.wait_for_consumers(120)
        outlet.push_sample([1.0])
        assert entered.wait(120)
        adapter.start_stream(current.put)
        outlet.push_sample([2.0])
        release.set()
        assert signal_frame_channels(current.get(timeout=120)) == [[2.0]]
    finally:
        release.set()
        adapter.disconnect()
    assert not original
    assert current.empty()
