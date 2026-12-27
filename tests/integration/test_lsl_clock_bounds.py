# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Live LSL clock bounds
"""Keep an inlet running across a timestamp that does not fit the frame contract."""

from __future__ import annotations

from queue import Queue
from uuid import uuid4

import pylsl
import pytest

from fluctara.contracts.frames import EventFrame, SignalFrame, TimeOrigin, TimeRole
from fluctara.devices.neuro.lsl_adapter import LslAdapter
from fluctara.devices.neuro.lsl_markers import LslMarkersAdapter


@pytest.mark.parametrize("kind", ["EEG", "Markers"])
def test_inlet_recovers_source_time_after_an_invalid_timestamp(kind: str) -> None:
    """Deliver each value once and recover clock authority on the next valid timestamp."""
    name = f"bounds-{uuid4().hex}"
    marker = kind == "Markers"
    info = pylsl.StreamInfo(
        name, kind, 1, 0.0 if marker else 256.0, "string" if marker else "float32", name
    )
    outlet = pylsl.StreamOutlet(info)
    adapter = LslMarkersAdapter(name=name) if marker else LslAdapter(name=name, stall_timeout=120)
    received: Queue[SignalFrame | EventFrame] = Queue()
    try:
        adapter.connect()
        adapter.start_stream(received.put)
        assert outlet.wait_for_consumers(120)
        for number, stamp in enumerate((1e11, 1e308, pylsl.local_clock()), start=1):
            outlet.push_sample([str(number)] if marker else [float(number)], timestamp=stamp)
            frame = received.get(timeout=120)
            assert frame.time.sequence == number
            if isinstance(frame, EventFrame):
                assert marker and frame.fields["marker"].value == str(number)
            else:
                assert not marker and frame.samples.values == [float(number)]
            fields = frame.model_dump()
            warnings = [q.code for q in frame.quality]
            if number < 3:
                assert frame.time.role is TimeRole.HOST_RECEIVE
                assert frame.time.origin is TimeOrigin.HOST_OBSERVED
                assert "lsl_source_clock_unverified" in warnings
                assert "source_timestamp_ns" not in fields
                assert "lsl_remote_timestamp_s" not in fields
            else:
                assert frame.time.role is TimeRole.EXPERIMENT_CORRECTED
                assert frame.time.origin is TimeOrigin.CORRECTED_ESTIMATE
                assert fields["lsl_remote_timestamp_s"] == stamp
                assert "lsl_source_clock_unverified" not in warnings
        assert adapter.is_streaming
        assert adapter.lost_reason is None
    finally:
        adapter.disconnect()
    assert received.empty()
