# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL channel units
"""Check physical dimensions from an LSL descriptor through a signal frame."""

from __future__ import annotations

import pylsl
import pytest

from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from fluctara.devices.neuro.lsl_frames import build_lsl_chunk_frame
from fluctara.devices.neuro.lsl_xml import (
    LSL_UNIT_NOT_DECLARED_QUALITY_CODE,
    LSL_UNIT_UNRECOGNISED_QUALITY_CODE,
    extract_lsl_stream_metadata,
    resolve_lsl_channel_unit,
)


@pytest.mark.parametrize(
    ("kind", "declared", "unit", "exponent"),
    [
        ("EEG", "µV", "uV", 0),
        ("EOG", "μV", "uV", 0),
        ("EMG", "Nanovolts", "uV", -3),
        ("ECG", "mV", "uV", 3),
        ("GSR", "mS", "uS", 3),
        ("EDA", "Siemens", "uS", 6),
        ("Mocap", "METRES", "mm", 3),
        ("Pupil", "μm", "mm", -3),
        ("Temperature", "CELSIUS", "Cel", 0),
        ("Accel", "m/s²", "m/s2", 0),
        ("Gyro", "rad/s", "rad/s", 0),
        ("Gaze", "rad", "rad", 0),
        ("Gaze", "Degrees", "deg", 0),
        ("fNIRS", "µmol/L", "umol/L", 0),
        ("PPG", "Percent", "%", 0),
    ],
)
def test_declared_units_apply_only_to_the_matching_dimension(
    kind: str, declared: str, unit: str, exponent: int
) -> None:
    """A channel override takes precedence and an incompatible unit stays unscaled."""
    selected = resolve_lsl_channel_unit(
        "ECG" if unit != "uV" else "GSR", f" {kind.upper()} ", f" {declared} "
    )
    assert selected[1:] == (unit, exponent, None)
    other = "ACC" if unit == "uV" else "EEG"
    mismatched = resolve_lsl_channel_unit(kind, other, declared)
    assert mismatched[0] == ("imu.acceleration" if other == "ACC" else "eeg.potential")
    assert mismatched[1:] == ("1", 0, LSL_UNIT_UNRECOGNISED_QUALITY_CODE)


def test_generic_samples_keep_only_their_own_alternate_units() -> None:
    """Optical concentrations and untyped samples are distinct from other unitless channels."""
    for symbol in ("Hz", "rad"):
        assert resolve_lsl_channel_unit("Stimulus set", "unknown", symbol) == (
            "stimulus_set.sample",
            symbol,
            0,
            None,
        )
        for kind in ("markers", "fnirs", "PPG", "RESP"):
            assert resolve_lsl_channel_unit(kind, None, symbol)[1:] == (
                "1",
                0,
                LSL_UNIT_UNRECOGNISED_QUALITY_CODE,
            )
    assert (
        resolve_lsl_channel_unit("custom", None, "mmol/L")[3] == LSL_UNIT_UNRECOGNISED_QUALITY_CODE
    )
    assert resolve_lsl_channel_unit("fnirs", None, "mmol/L") == ("optical.fnirs", "mmol/L", 0, None)


def test_mixed_stream_converts_once_and_warns_at_the_original_channel() -> None:
    """Real pylsl metadata keeps scaling, warning indices and sample order in a signal frame."""
    channels: list[tuple[str, str, str, str, float]] = [
        ("ECG", "mV", "ecg.potential", "uV", 1000.0),
        ("GSR", "nS", "eda.conductance", "uS", 0.001),
        ("Pupil", "cm", "ocular.pupil_diameter", "mm", 10.0),
        ("EEG", "mS", "eeg.potential", "1", 1.0),
        ("EEG", "MV", "eeg.potential", "1", 1.0),
        ("other", "", "eeg.potential", "uV", 1.0),
        ("Gyro", "rad/s", "imu.angular_velocity", "rad/s", 1.0),
    ]
    info = pylsl.StreamInfo("Mixed", "EEG", len(channels), 250.0, "float32", "unit-study")
    descriptor = info.desc().append_child("channels")
    for i, (kind, symbol, _, _, _) in enumerate(channels):
        channel = descriptor.append_child("channel")
        channel.append_child_value("label", f"c{i}")
        channel.append_child_value("type", kind)
        if symbol:
            channel.append_child_value("unit", symbol)
    metadata = extract_lsl_stream_metadata(
        info,
        fallback_name="Mixed",
        fallback_type="EEG",
        fallback_source_id="unit-study",
        nominal_srate=250.0,
        channel_count=len(channels),
    )
    assert metadata.metadata_warning is None
    factory = SignalFrameFactory(
        stream_id="lsl.mixed",
        source_id="unit-study",
        source_kind="lsl.eeg",
        channels=[
            SignalChannel(spec.channel_id, spec.measure_id, spec.unit_ucum)
            for spec in metadata.channels
        ],
        sample_rate_hz=250,
        epoch_id="units",
        simulated=True,
    )
    samples = [[float(i + 1), -float(i + 1)] for i in range(len(channels))]
    frame = build_lsl_chunk_frame(
        factory,
        samples,
        metadata.channels,
        [1.0, 1.004],
        sequence=1,
        arrival_mono_ns=1_004_000_000,
        clock_state=None,
    )
    assert [(c.channel_id, c.measure_id, c.unit_ucum) for c in frame.channels] == [
        (f"c{i}", measure, unit) for i, (_, _, measure, unit, _) in enumerate(channels)
    ]
    assert frame.samples.values == [
        v * scale for row, (_, _, _, _, scale) in zip(samples, channels, strict=True) for v in row
    ]
    assert [(q.channel_index, q.code) for q in frame.quality if q.channel_index is not None] == [
        (3, LSL_UNIT_UNRECOGNISED_QUALITY_CODE),
        (4, LSL_UNIT_UNRECOGNISED_QUALITY_CODE),
        (5, LSL_UNIT_NOT_DECLARED_QUALITY_CODE),
    ]
