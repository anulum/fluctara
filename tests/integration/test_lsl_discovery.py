# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Live Lab Streaming Layer source selection
"""Select a live signal or marker after an earlier, partial match on the local LSL network."""

from __future__ import annotations

import time
from queue import Queue
from types import CodeType
from uuid import uuid4

import pylsl
import pytest

from fluctara.contracts.frames import EventFrame, SignalFrame
from fluctara.devices.frames import signal_frame_channels
from fluctara.devices.neuro.lsl_adapter import LslAdapter
from fluctara.devices.neuro.lsl_markers import LslMarkersAdapter
from tests.unit._device_events import at_entry

SEARCH_S = 120.0


@pytest.mark.parametrize("markers", [False, True], ids=["signal", "markers"])
def test_a_later_exact_match_is_used_without_waiting_out_the_search(markers: bool) -> None:
    """Offer the right source only once the inlet is reading an unrelated advertisement."""
    key = uuid4().hex
    name = f"Čítanie '{key}' \"A\""
    kind = f"triggers-{key}" if markers else f"potential-{key}"
    rate = 0.0 if markers else 250.0
    fmt = "string" if markers else "float32"
    same_type = pylsl.StreamOutlet(pylsl.StreamInfo(name.lower(), kind, 1, rate, fmt, f"{key}-a"))
    same_name = pylsl.StreamOutlet(pylsl.StreamInfo(name, kind.upper(), 1, rate, fmt, f"{key}-b"))
    offered: list[pylsl.StreamOutlet] = []

    def offer_source(_code: CodeType) -> None:
        if not offered:
            offered.append(pylsl.StreamOutlet(pylsl.StreamInfo(name, kind, 1, rate, fmt, key)))

    adapter = (
        LslMarkersAdapter(stream_type=kind, name=name, resolve_timeout=SEARCH_S)
        if markers
        else LslAdapter(stream_type=kind, name=name, resolve_timeout=SEARCH_S, stall_timeout=120)
    )
    received: Queue[SignalFrame | EventFrame] = Queue()
    try:
        with at_entry(offer_source, pylsl.StreamInfo.type.__code__):
            started = time.monotonic()
            adapter.connect()
            assert time.monotonic() - started < SEARCH_S
        assert adapter.metadata is not None
        assert adapter.metadata.source_id == key
        adapter.start_stream(received.put)
        (outlet,) = offered
        assert outlet.wait_for_consumers(120)
        assert not same_type.have_consumers()
        assert not same_name.have_consumers()
        outlet.push_sample(["ready"] if markers else [2.5])
        frame = received.get(timeout=120)
        assert frame.source.source_id == key
        if markers:
            assert isinstance(frame, EventFrame)
            assert frame.fields["marker"].value == "ready"
        else:
            assert isinstance(frame, SignalFrame)
            assert signal_frame_channels(frame) == [[2.5]]
    finally:
        adapter.disconnect()


@pytest.mark.parametrize("timeout", [0.0, -1.0, float("inf"), -float("inf"), float("nan")])
@pytest.mark.parametrize("inlet", [LslAdapter, LslMarkersAdapter])
def test_invalid_discovery_deadline_is_refused_before_connection(
    inlet: type[LslAdapter] | type[LslMarkersAdapter], timeout: float
) -> None:
    """An invalid search interval must never start a native resolver."""
    with pytest.raises(ValueError, match="resolve_timeout"):
        inlet(resolve_timeout=timeout)


def test_a_different_outlet_cannot_replace_an_instance_after_restart() -> None:
    """Type, name and source ID can be identical across two distinct runs."""
    key = uuid4().hex
    info = pylsl.StreamInfo(key, "EEG", 1, 128.0, "float32", key)
    first = pylsl.StreamOutlet(info)
    original_uid = first.get_info().uid()
    del first
    current = pylsl.StreamOutlet(pylsl.StreamInfo(key, "EEG", 1, 128.0, "float32", key))
    current_uid = current.get_info().uid()
    assert original_uid != current_uid
    adapter = LslAdapter(name=key, stall_timeout=120)
    try:
        with pytest.raises(RuntimeError, match="no LSL stream found"):
            adapter.connect(outlet_uid=original_uid)
        assert not adapter.is_connected
        assert not current.have_consumers()
        adapter.connect(outlet_uid=current_uid)
        received: Queue[SignalFrame] = Queue()
        adapter.start_stream(received.put)
        assert current.wait_for_consumers(120)
        current.push_sample([3.25])
        frame = received.get(timeout=120)
        assert frame.source.source_id == key
        assert signal_frame_channels(frame) == [[3.25]]
    finally:
        adapter.disconnect()
