# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL electrode locations
"""Compare positions from the same native channel description across LSL readers."""

from __future__ import annotations

import sys
from queue import Queue
from uuid import uuid4

import pylsl
import pytest

from fluctara.contracts.frames import SignalFrame
from fluctara.devices.frames import signal_frame_channels
from fluctara.devices.neuro.lsl_adapter import LslAdapter
from fluctara.devices.neuro.lsl_profiles import LslUnsupportedLocationUnitError, parse_lsl_desc_xml
from fluctara.devices.neuro.lsl_xml import LslStreamMetadata, extract_lsl_stream_metadata


def _electrodes(
    positions: list[tuple[str | None, float]], *, unit_tag: str = "unit"
) -> pylsl.StreamInfo:
    """Give each electrode an independent position unit and a voltage in millivolts."""
    name = f"electrodes-{uuid4().hex}"
    info = pylsl.StreamInfo(name, "EEG", len(positions), 256.0, "float32", name)
    channels = info.desc().append_child("channels")
    for i, (unit, x) in enumerate(positions):
        channel = channels.append_child("channel")
        channel.append_child_value("label", f"F{i}")
        channel.append_child_value("unit", "mV")
        channel.append_child_value("type", "EEG")
        loc = channel.append_child("location")
        loc.append_child_value("X", str(x))
        loc.append_child_value("Y", "0.012")
        loc.append_child_value("Z", "0.03")
        if unit is not None:
            loc.append_child_value(unit_tag, unit)
    return info


def _receive_sample(
    info: pylsl.StreamInfo, values: list[float]
) -> tuple[LslStreamMetadata, list[list[int | float]]]:
    """Read the metadata and one signal frame through a fresh local inlet."""
    outlet = pylsl.StreamOutlet(info)
    adapter = LslAdapter(name=info.name(), stall_timeout=120)
    frames: Queue[SignalFrame] = Queue()
    try:
        adapter.connect()
        metadata = adapter.metadata
        assert metadata is not None
        adapter.start_stream(frames.put)
        assert outlet.wait_for_consumers(120)
        outlet.push_sample(values)
        return metadata, signal_frame_channels(frames.get(timeout=120))
    finally:
        adapter.disconnect()


def test_live_inlet_and_profile_agree_on_positions_in_millimetres() -> None:
    """Scale only coordinates, keeping channel order and voltage units intact."""
    units = [None, "mm", "cm", "m", " CENTIMETRES ", "Meters"]
    info = _electrodes([(unit, -0.065) for unit in units])
    expected = [
        (-0.065, 0.012, 0.03),
        (-0.065, 0.012, 0.03),
        (-0.65, 0.12, 0.3),
        (-65.0, 12.0, 30.0),
        (-0.65, 0.12, 0.3),
        (-65.0, 12.0, 30.0),
    ]
    profile = parse_lsl_desc_xml(info.as_xml())
    assert [c.location_mm for c in profile.channels] == expected
    metadata, sample = _receive_sample(info, [(i + 1) / 8 for i in range(len(units))])
    assert metadata.metadata_warning is None
    assert [c.location_mm for c in metadata.channels] == expected
    assert [c.label for c in metadata.channels] == [f"F{i}" for i in range(len(units))]
    assert all(c.unit_ucum == "uV" and c.scale_exponent == 3 for c in metadata.channels)
    assert sample == [[125.0 * (i + 1)] for i in range(len(units))]


@pytest.mark.parametrize("described", [0, 1, 3])
def test_samples_have_the_declared_width_whatever_the_header_lists(described: int) -> None:
    """Describe two channels for a stream of two, also when its header lists none, one or three."""
    name = f"width-{uuid4().hex}"
    info = pylsl.StreamInfo(name, "EEG", 2, 256.0, "float32", name)
    channels = info.desc().append_child("channels")
    for i in range(described):
        channels.append_child("channel").append_child_value("label", f"F{i}")
    metadata, sample = _receive_sample(info, [0.25, -0.125])
    assert metadata.channel_count == len(metadata.channels) == len(sample) == 2
    assert (metadata.metadata_warning is None) is (described == 0)
    assert sample == [[0.25], [-0.125]]


def test_location_unit_tag_is_case_insensitive_but_its_symbol_is_not() -> None:
    """Use the declared scale for a capitalised tag and refuse uppercase SI symbols."""
    info = _electrodes([("m", 0.125), ("M", 0.125)], unit_tag="Unit")
    metadata, sample = _receive_sample(info, [0.25, -0.125])
    assert [c.location_mm for c in metadata.channels] == [(125.0, 12.0, 30.0), None]
    assert sample == [[250.0], [-125.0]]


@pytest.mark.parametrize("unit", ["M", "CM", "in", "pixels"])
def test_unsupported_position_unit_omits_only_that_location(unit: str) -> None:
    """Profile mapping refuses invalid units, while the live reader retains the signals."""
    info = _electrodes([(unit, 10.0), ("mm", -25.0)])
    with pytest.raises(LslUnsupportedLocationUnitError):
        parse_lsl_desc_xml(info.as_xml())
    meta = extract_lsl_stream_metadata(
        info,
        fallback_name=info.name(),
        fallback_type=info.type(),
        fallback_source_id=info.source_id(),
        nominal_srate=info.nominal_srate(),
        channel_count=info.channel_count(),
    )
    assert [(c.label, c.location_mm) for c in meta.channels] == [
        ("F0", None),
        ("F1", (-25.0, 0.012, 0.03)),
    ]
    assert all(c.scale_exponent == 3 and c.unit_warning_code is None for c in meta.channels)


def test_unrepresentable_position_leaves_the_recorded_signal_usable() -> None:
    """Drop an overflowing position without changing valid neighbouring signals."""
    limit = sys.float_info.max
    info = _electrodes([("m", -limit), ("mm", limit)])
    with pytest.raises(ValueError, match="finite in millimetres"):
        parse_lsl_desc_xml(info.as_xml())
    metadata, sample = _receive_sample(info, [0.125, -0.25])
    assert [c.location_mm for c in metadata.channels] == [None, (limit, 0.012, 0.03)]
    assert sample == [[125.0], [-250.0]]
