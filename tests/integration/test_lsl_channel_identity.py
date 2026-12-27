# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL channel identity across recording and replay
"""Keep the original channel order and labels when a label already contains a suffix."""

from __future__ import annotations

from uuid import uuid4

import pylsl
import pytest

from fluctara.devices.bench.lsl_codec import (
    channel_specs_from_capture,
    lsl_stream_capture_from_metadata,
)
from fluctara.devices.bench.replay import replay_lsl_capture
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.frames import signal_frame_channels
from fluctara.devices.neuro.lsl_xml import extract_lsl_stream_metadata
from tests.integration.lsl_bench_outlet import record_from_outlet


def _stream(labels: list[str]) -> pylsl.StreamInfo:
    """Declare each incoming electrode exactly as labelled by the publisher."""
    name = f"cap-{uuid4().hex}"
    info = pylsl.StreamInfo(name, "EEG", len(labels), 256.0, "float32", name)
    channels = info.desc().append_child("channels")
    for label in labels:
        node = channels.append_child("channel")
        node.append_child_value("label", label)
        node.append_child_value("type", "EEG")
        node.append_child_value("unit", "mV")
    return info


@pytest.mark.parametrize(
    ("labels", "expected"),
    [
        (["Fp1", "Fp1", "Fp1"], ["fp1", "fp1.1", "fp1.2"]),
        (["Fp1", "FP1", "Fp1.1"], ["fp1", "fp1.1", "fp1.1.2"]),
        (["Fp1", "Fp1.2", "FP1"], ["fp1", "fp1.2", "fp1.2.1"]),
        (["Cz", "Cz.3", "Cz.3.1", "cz"], ["cz", "cz.3", "cz.3.1", "cz.3.2"]),
        (["Ch_2", "Ch_2.2", "!!!"], ["ch_2", "ch_2.2", "ch_2.2.1"]),
    ],
)
def test_saved_descriptor_preserves_unique_channel_ids(
    labels: list[str], expected: list[str]
) -> None:
    """Keep ordinary identifiers and disambiguate a suffix already used by another channel."""
    info = _stream(labels)
    metadata = extract_lsl_stream_metadata(
        info,
        fallback_name=info.name(),
        fallback_type=info.type(),
        fallback_source_id=info.source_id(),
        nominal_srate=info.nominal_srate(),
        channel_count=info.channel_count(),
    )
    saved = lsl_stream_capture_from_metadata(metadata)
    restored = channel_specs_from_capture(saved)
    assert [channel.channel_id for channel in restored] == expected
    assert [channel.label for channel in restored] == labels
    assert [channel.index for channel in restored] == list(range(len(labels)))


def test_live_recording_replays_channels_with_conflicting_labels() -> None:
    """Replay every reading with its original electrode and conversion factor."""
    labels = ["Fp1", "Fp1.3", "Fp1.3.1", "Fp1"]
    expected = ["fp1", "fp1.3", "fp1.3.1", "fp1.3.2"]
    values = [0.125, -0.25, 0.5, 1.0]
    capture = record_from_outlet(_stream(labels), [values] * 8, case="identity")
    assert capture.lsl_stream is not None
    assert [c.label for c in capture.lsl_stream.channels] == labels
    assert [c.channel_id for c in capture.lsl_stream.channels] == expected
    replay = replay_lsl_capture(capture, DEVICE_CATALOG[DeviceType.LSL_STREAM])
    assert replay.matches
    assert replay.frames
    for frame in replay.frames:
        assert [c.channel_id for c in frame.channels] == expected
        readings = signal_frame_channels(frame)
        assert len(readings) == len(values)
        for samples, value in zip(readings, values, strict=True):
            assert samples and all(v == value * 1000.0 for v in samples)
