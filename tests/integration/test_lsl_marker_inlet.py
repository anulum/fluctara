# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL marker discovery and source loss
"""Exercise discovery, channel warnings and outlet loss with the installed driver."""

from __future__ import annotations

import time
from queue import Queue
from uuid import uuid4

import pylsl
import pytest

from fluctara.contracts.frames import EventFrame, TimeOrigin, TimeRole
from fluctara.devices.errors import STREAM_LOST_TRANSPORT_ERROR
from fluctara.devices.neuro.lsl_markers import LslMarkersAdapter
from fluctara.devices.neuro.lsl_xml import LSL_XML_FALLBACK_QUALITY_CODE


def test_marker_name_must_match_even_with_a_publisher_of_the_right_type() -> None:
    """A different marker source cannot satisfy an explicit name request."""
    name = f"markers-{uuid4().hex}"
    info = pylsl.StreamInfo(name, "Markers", 1, 0.0, "string", name)
    outlet = pylsl.StreamOutlet(info)
    adapter = LslMarkersAdapter(name=f"{name}-missing")
    try:
        with pytest.raises(RuntimeError, match="no LSL marker stream found") as exc:
            adapter.connect()
        assert f"{name}-missing" in str(exc.value)
        assert not adapter.is_connected
        assert not adapter.is_streaming
        assert adapter.metadata is None
    finally:
        adapter.disconnect()
        del outlet


def test_marker_loss_without_listener_retains_the_last_source() -> None:
    """An irregular source can vanish after one valid event without a loss handler."""
    name = f"markers-{uuid4().hex}"
    # Resolve by type alone without competing with any other publisher on the host.
    kind = f"Markers-{uuid4().hex}"
    info = pylsl.StreamInfo(name, kind, 1, 0.0, "string", name)
    channels = info.desc().append_child("channels")
    for label in ("go", "stop"):
        channels.append_child("channel").append_child_value("label", label)
    outlet = pylsl.StreamOutlet(info)
    adapter = LslMarkersAdapter(stream_type=kind, resolve_timeout=120.0)
    events: Queue[EventFrame] = Queue()
    try:
        adapter.connect()
        assert adapter.is_connected
        assert adapter.stream_id == f"lsl.markers:{name}"
        assert adapter.metadata is not None
        assert adapter.metadata.nominal_srate == 0.0
        assert (
            adapter.metadata.metadata_warning == "LSL XML declared 2 channels for 1-channel stream"
        )
        adapter.start_stream(events.put)
        assert outlet.wait_for_consumers(120)
        outlet.push_sample(["go"])
        event = events.get(timeout=120)
        assert event.fields["marker"].value == "go"
        assert event.source.source_id == name
        assert event.time.role is TimeRole.EXPERIMENT_CORRECTED
        assert event.time.origin is TimeOrigin.CORRECTED_ESTIMATE
        assert any(q.code == LSL_XML_FALLBACK_QUALITY_CODE for q in event.quality)

        del outlet
        deadline = time.monotonic() + 120
        while adapter.is_connected and time.monotonic() < deadline:
            time.sleep(0.01)
        assert adapter.lost_reason == STREAM_LOST_TRANSPORT_ERROR
        assert not adapter.is_connected
        assert not adapter.is_streaming
        assert adapter.events_received == 1
        assert events.empty()
        unverified = adapter.build_marker_event(["cue"], None, arrival_mono_ns=5_000)
        assert unverified.time.role is TimeRole.HOST_RECEIVE
        assert unverified.time.origin is TimeOrigin.HOST_OBSERVED
        assert {q.code for q in unverified.quality} == {
            "lsl_source_clock_unverified",
            LSL_XML_FALLBACK_QUALITY_CODE,
        }
    finally:
        adapter.disconnect()


@pytest.mark.parametrize("width", [1, 2], ids=["scalar", "vector"])
def test_bad_numeric_marker_does_not_discard_the_rest_of_the_chunk(width: int) -> None:
    """Keep valid event order and timestamp indices on either side of a rejected marker."""
    name = f"numeric-{uuid4().hex}"
    info = pylsl.StreamInfo(name, "Markers", width, 0.0, "double64", name)
    outlet = pylsl.StreamOutlet(info, chunk_size=3)
    adapter = LslMarkersAdapter(name=name, resolve_timeout=120.0)
    events: Queue[EventFrame] = Queue()
    lost: Queue[str] = Queue()

    def close_on_loss(reason: str) -> None:
        """Release the failed inlet from its own loss notification."""
        adapter.disconnect()
        lost.put(reason)

    try:
        adapter.connect()
        assert adapter.is_connected
        assert adapter.stream_id == f"lsl.markers:{name}"
        assert adapter.metadata is not None
        assert adapter.metadata.source_id == outlet.get_info().source_id()
        assert adapter.metadata.channel_count == width
        adapter.start_stream(events.put, close_on_loss)
        assert outlet.wait_for_consumers(120)
        now = pylsl.local_clock()
        stamps = [now - 0.02, now - 0.01, now]
        samples = [[1.0] * width, [2.0] * (width - 1) + [float("nan")], [3.0] * width]
        outlet.push_chunk(samples, timestamp=stamps)
        first, third = events.get(timeout=120), events.get(timeout=120)
        assert first.time.sequence == 1 and third.time.sequence == 2
        assert first.time.epoch_id == third.time.epoch_id
        for event, index in ((first, 0), (third, 2)):
            if width == 1:
                assert event.fields["marker"].value == samples[index][0]
            else:
                assert event.fields["values"].value == samples[index]
            assert event.time.role is TimeRole.EXPERIMENT_CORRECTED
            assert event.time.origin is TimeOrigin.CORRECTED_ESTIMATE
            assert event.model_dump()["lsl_remote_timestamp_s"] == stamps[index]
        assert adapter.events_received == 2
        assert adapter.events_rejected == 1
        assert adapter.is_connected and adapter.is_streaming
        assert adapter.lost_reason is None and lost.empty()

        del outlet
        assert lost.get(timeout=120) == STREAM_LOST_TRANSPORT_ERROR
        assert adapter.lost_reason == STREAM_LOST_TRANSPORT_ERROR
        assert not adapter.is_connected
        assert not adapter.is_streaming
    finally:
        adapter.disconnect()
    assert events.empty()
    assert lost.empty()
    assert adapter.events_received == 2
    assert adapter.events_rejected == 1


def test_reopening_markers_starts_a_new_sequence_and_keeps_receiver_counts() -> None:
    """A direct conversion shares its live epoch and a new inlet gets a new epoch."""
    name = f"reopened-{uuid4().hex}"
    info = pylsl.StreamInfo(name, "Markers", 1, 0.0, "string", name)
    desc = info.desc()
    desc.append_child_value("manufacturer", "Instrument")
    desc.append_child_value("model", "Panel")
    outlet = pylsl.StreamOutlet(info)
    adapter = LslMarkersAdapter(name=name, resolve_timeout=120.0)
    events: Queue[EventFrame] = Queue()
    try:
        adapter.connect()
        adapter.start_stream(events.put)
        assert outlet.wait_for_consumers(120)
        outlet.push_sample(["start"])
        first = events.get(timeout=120)
        assert first.time.sequence == 1
        assert first.source.manufacturer == "Instrument" and first.source.model == "Panel"
        direct = adapter.build_marker_event(["note"], None)
        assert direct.time.sequence == 2
        assert direct.time.epoch_id == first.time.epoch_id
        assert adapter.events_received == 1
        adapter.disconnect()

        adapter.connect()
        reopened = adapter.build_marker_event(["restart"], None)
        assert reopened.time.sequence == 1
        assert reopened.time.epoch_id != first.time.epoch_id
        assert reopened.source == first.source
        assert reopened.stream_id == first.stream_id
        assert adapter.events_received == 1 and adapter.events_rejected == 0
    finally:
        adapter.disconnect()
    assert events.empty()
