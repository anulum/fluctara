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
    adapter = LslMarkersAdapter(stream_type=kind)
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
