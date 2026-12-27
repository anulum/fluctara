# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Units of LSL motion in the compact device view
"""Read a live LSL motion outlet and compare its frame with the compact device view."""

from __future__ import annotations

import math
import threading
import time
import uuid

import pylsl
import pytest

from fluctara.contracts.frames import SignalFrame
from fluctara.devices.frames import signal_frame_channels, signal_frame_to_device_data
from fluctara.devices.neuro.lsl_adapter import LslAdapter

WAIT_S = 120.0
RESOLVE_S = 2.0


@pytest.mark.parametrize(
    ("stream_type", "declared", "unit", "key", "sample", "shown"),
    [
        ("ACC", "m/s^2", "m/s2", "accel_channels", 9.80665, 1.0),
        ("ACC", "g", "g", "accel_channels", 0.5, 0.5),
        ("Gyro", "rad/s", "rad/s", "gyro_channels", math.pi, 180.0),
        ("Gyro", "dps", "deg/s", "gyro_channels", 90.0, 90.0),
    ],
)
def test_the_compact_view_shows_lsl_motion_in_g_and_degrees_per_second(
    stream_type: str, declared: str, unit: str, key: str, sample: float, shown: float
) -> None:
    """The view converts the declared unit; the canonical frame keeps the sample as sent."""
    name = f"motion-{uuid.uuid4().hex[:10]}"
    info = pylsl.StreamInfo(name, stream_type, 1, 100.0, "double64", f"{name}-source")
    channel = info.desc().append_child("channels").append_child("channel")
    channel.append_child_value("label", "x")
    channel.append_child_value("unit", declared)
    outlet = pylsl.StreamOutlet(info)
    frames: list[SignalFrame] = []
    arrived = threading.Event()

    def keep(frame: SignalFrame) -> None:
        frames.append(frame)
        arrived.set()

    adapter = LslAdapter(stream_type=stream_type, name=name, resolve_timeout=RESOLVE_S)
    adapter.connect()
    try:
        adapter.start_stream(keep)
        deadline = time.monotonic() + WAIT_S
        while not arrived.is_set() and time.monotonic() < deadline:
            outlet.push_chunk([[sample]] * 10)
            time.sleep(0.05)
    finally:
        adapter.disconnect()

    assert frames, "the outlet delivered no frame"
    assert frames[0].channels[0].unit_ucum == unit
    native = signal_frame_channels(frames[0])[0]
    assert native == pytest.approx([sample] * len(native))
    view = signal_frame_to_device_data(frames[0])[key][0]
    assert view == pytest.approx([shown] * len(native))
