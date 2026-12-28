# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL XML metadata and sampled frames
"""Check LSL metadata, channel units and sampled frames."""

from __future__ import annotations

import pytest

from fluctara.devices.bench.lsl_codec import REPLAY_HOST_BASE_NS
from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from fluctara.devices.neuro.lsl_frames import LslChunkClockState, build_lsl_chunk_frame
from fluctara.devices.neuro.lsl_xml import (
    LSL_UNIT_NOT_DECLARED_QUALITY_CODE,
    LSL_UNIT_UNRECOGNISED_QUALITY_CODE,
    LSL_XML_FALLBACK_QUALITY_CODE,
    MAX_LSL_XML_BYTES,
    MAX_LSL_XML_DEPTH,
    LslXmlError,
    default_lsl_channels,
    parse_lsl_stream_metadata,
    parse_lsl_xml_document,
    resolve_lsl_channel_unit,
    resolve_lsl_modality_and_unit,
    sanitise_lsl_text,
    unit_warning_detail,
)


def test_lsl_xml_security_and_modality_unit_normalisation() -> None:
    """Reject DTD/ENTITY/oversize/malformed XML and normalise all LSL modalities and units."""
    assert sanitise_lsl_text(None) is None
    assert sanitise_lsl_text("   \x00\x1f  ") is None
    assert sanitise_lsl_text("  Lab\x00Rig  ", max_length=6) == "Lab Ri"

    with pytest.raises(LslXmlError, match="exceeds"):
        parse_lsl_xml_document("<info>" + "a" * MAX_LSL_XML_BYTES + "</info>")
    with pytest.raises(LslXmlError, match="depth or node bounds"):
        parse_lsl_xml_document("<a>" * (MAX_LSL_XML_DEPTH + 1) + "</a>" * (MAX_LSL_XML_DEPTH + 1))
    with pytest.raises(LslXmlError, match="DTD or ENTITY"):
        parse_lsl_xml_document("<!DOCTYPE foo [<!ENTITY x 'y'>]><info/>")
    with pytest.raises(LslXmlError, match="malformed"):
        parse_lsl_xml_document("<info><desc></info>")
    assert parse_lsl_xml_document("<info><desc/></info>").tag == "info"

    assert resolve_lsl_modality_and_unit("EEG", None, "V") == ("eeg.potential", "uV", 6)
    assert resolve_lsl_modality_and_unit("EEG", None, "microvolts") == ("eeg.potential", "uV", 0)
    assert resolve_lsl_modality_and_unit("EEG", "EMG", "mV") == ("emg.potential", "uV", 3)
    assert resolve_lsl_modality_and_unit("ECG", None, "µV") == ("ecg.potential", "uV", 0)
    assert resolve_lsl_modality_and_unit("EOG", None, "nV") == ("eog.potential", "uV", -3)
    assert resolve_lsl_modality_and_unit("EDA", None, "mS") == ("eda.conductance", "uS", 3)
    assert resolve_lsl_modality_and_unit("Pupil", None, "m") == ("ocular.pupil_diameter", "mm", 3)
    assert resolve_lsl_modality_and_unit("Temp", None, "°C") == ("skin.temperature", "Cel", 0)
    assert resolve_lsl_modality_and_unit("ACC", None, "g") == ("imu.acceleration", "g", 0)
    assert resolve_lsl_modality_and_unit("ACC", None, "m/s^2") == ("imu.acceleration", "m/s2", 0)
    assert resolve_lsl_modality_and_unit("Gyro", None, "dps") == (
        "imu.angular_velocity",
        "deg/s",
        0,
    )
    assert resolve_lsl_modality_and_unit("Gyro", None, "rad/s") == (
        "imu.angular_velocity",
        "rad/s",
        0,
    )
    assert resolve_lsl_modality_and_unit("Gaze", None, "deg") == ("ocular.gaze", "deg", 0)
    assert resolve_lsl_channel_unit("Gaze", None, "rad") == ("ocular.gaze", "rad", 0, None)
    assert resolve_lsl_modality_and_unit("fNIRS", None, "µmol/L") == ("optical.fnirs", "umol/L", 0)
    assert resolve_lsl_modality_and_unit("Resp", None, "Percent") == ("respiration.effort", "%", 0)
    assert resolve_lsl_channel_unit("Stimulus", None, "Hz") == ("stimulus.sample", "Hz", 0, None)
    assert resolve_lsl_channel_unit("PPG", None, "1") == ("ppg.optical", "1", 0, None)
    assert resolve_lsl_channel_unit("Markers", None, None) == ("event.marker", "1", 0, None)

    # Unrecognised declared units (including wrong-case UCUM symbols like MV/ms and cross-dimension
    # units like Hz, m/s2, umol/L, %, uS on EEG) must NEVER be relabelled as physical units.
    for unrecognised in (
        "counts",
        "ADC",
        "raw",
        "kV",
        "MV",
        "uS",
        "Hz",
        "m/s2",
        "umol/L",
        "%",
        "arbitrary",
    ):
        assert resolve_lsl_channel_unit("EEG", None, unrecognised) == (
            "eeg.potential",
            "1",
            0,
            LSL_UNIT_UNRECOGNISED_QUALITY_CODE,
        )
        assert resolve_lsl_modality_and_unit("EEG", None, unrecognised) == (
            "eeg.potential",
            "1",
            0,
        )
    for time_symbol in ("s", "ms", "us"):
        assert resolve_lsl_channel_unit("EDA", None, time_symbol) == (
            "eda.conductance",
            "1",
            0,
            LSL_UNIT_UNRECOGNISED_QUALITY_CODE,
        )
    for st_type, bad_unit, expected_measure in (
        ("Pupil", "M", "ocular.pupil_diameter"),
        ("ACC", "V", "imu.acceleration"),
        ("Gyro", "V", "imu.angular_velocity"),
        ("Gaze", "V", "ocular.gaze"),
        ("PPG", "Hz", "ppg.optical"),
    ):
        assert resolve_lsl_channel_unit(st_type, None, bad_unit) == (
            expected_measure,
            "1",
            0,
            LSL_UNIT_UNRECOGNISED_QUALITY_CODE,
        )

    # Omitted units on non-marker channels keep the modality default unscaled with a warning.
    for omitted in (None, "", "   "):
        assert resolve_lsl_channel_unit("EEG", None, omitted) == (
            "eeg.potential",
            "uV",
            0,
            LSL_UNIT_NOT_DECLARED_QUALITY_CODE,
        )
    assert resolve_lsl_channel_unit("CustomSensor", None, None) == (
        "customsensor.sample",
        "1",
        0,
        LSL_UNIT_NOT_DECLARED_QUALITY_CODE,
    )
    assert resolve_lsl_modality_and_unit("CustomSensor", None, None) == (
        "customsensor.sample",
        "1",
        0,
    )
    assert resolve_lsl_modality_and_unit("!!!", None, "") == ("lsl.sample", "1", 0)
    assert "omitted <unit>" in unit_warning_detail(
        channel_id="fp1",
        unit_ucum="uV",
        warning_code=LSL_UNIT_NOT_DECLARED_QUALITY_CODE,
    )
    assert "unrecognised <unit>" in unit_warning_detail(
        channel_id="fp2",
        unit_ucum="1",
        warning_code=LSL_UNIT_UNRECOGNISED_QUALITY_CODE,
    )


def test_build_lsl_chunk_frame_warning_and_unverified_branches() -> None:
    """Shared ``build_lsl_chunk_frame`` attaches XML fallback and clock warnings cleanly."""
    specs = default_lsl_channels("EEG", 1)
    factory = SignalFrameFactory(
        stream_id="lsl:test",
        source_id="lsl:test",
        source_kind="lsl.eeg",
        channels=[SignalChannel("lsl.channel.0", "eeg.potential", "uV")],
        sample_rate_hz=250.0,
        epoch_id="ep-1",
        simulated=False,
    )
    frame_unverified = build_lsl_chunk_frame(
        factory,
        [[1.0, 2.0]],
        specs,
        [float("nan"), 1.0],
        sequence=1,
        arrival_mono_ns=1_000_000,
        clock_state=LslChunkClockState(0.0, 1.0, 1_000_000, 1_000_000),
        metadata_warning="malformed XML",
    )
    codes = [q.code for q in frame_unverified.quality]
    assert LSL_XML_FALLBACK_QUALITY_CODE in codes
    assert "lsl_source_clock_unverified" in codes
    assert LSL_UNIT_NOT_DECLARED_QUALITY_CODE in codes

    # Verify per-channel unit warnings on clock-verified frames: valid vs omitted vs unrecognised.
    mixed_xml = """
    <info><desc><channels>
      <channel><label>Fp1</label><type>EEG</type><unit>V</unit></channel>
      <channel><label>Fp2</label><type>EEG</type></channel>
      <channel><label>Raw1</label><type>EEG</type><unit>counts</unit></channel>
    </channels></desc></info>
    """
    mixed_meta = parse_lsl_stream_metadata(
        mixed_xml,
        fallback_name="MixedUnits",
        fallback_type="EEG",
        fallback_source_id="src-mixed",
        nominal_srate=250.0,
        channel_count=3,
    )
    assert [c.unit_ucum for c in mixed_meta.channels] == ["uV", "uV", "1"]
    assert [c.scale_exponent for c in mixed_meta.channels] == [6, 0, 0]
    assert [c.unit_warning_code for c in mixed_meta.channels] == [
        None,
        LSL_UNIT_NOT_DECLARED_QUALITY_CODE,
        LSL_UNIT_UNRECOGNISED_QUALITY_CODE,
    ]
    mixed_factory = SignalFrameFactory(
        stream_id="lsl:mixed",
        source_id="lsl:mixed",
        source_kind="lsl.eeg",
        channels=[
            SignalChannel(c.channel_id, c.measure_id, c.unit_ucum) for c in mixed_meta.channels
        ],
        sample_rate_hz=250.0,
        epoch_id="ep-mixed",
        simulated=False,
    )
    mixed_frame = build_lsl_chunk_frame(
        mixed_factory,
        [[2e-6, 3e-6], [10.0, 20.0], [512.0, 513.0]],
        mixed_meta.channels,
        [10.0, 10.004],
        sequence=1,
        arrival_mono_ns=2_000_000,
        clock_state=LslChunkClockState(0.0, 10.0, 2_000_000, 1_000_000),
    )
    assert [(q.code, q.channel_index) for q in mixed_frame.quality] == [
        (LSL_UNIT_NOT_DECLARED_QUALITY_CODE, 1),
        (LSL_UNIT_UNRECOGNISED_QUALITY_CODE, 2),
    ]
    assert mixed_frame.channels[2].unit_ucum == "1"
    from fluctara.devices.frames import signal_frame_channels

    mixed_vals = signal_frame_channels(mixed_frame)
    assert mixed_vals[0] == pytest.approx([2.0, 3.0])
    assert mixed_vals[1] == pytest.approx([10.0, 20.0])
    assert mixed_vals[2] == pytest.approx([512.0, 513.0])

    # Live-vs-replay digest invariance across large host uptime (5e15 ns vs 1e12 ns base).
    from fluctara.devices.bench.replay import decoded_content_digest

    delta_lsl = 0.0123456786
    live_base = 5_000_000_000_000_123
    replay_base = REPLAY_HOST_BASE_NS
    frame_live = build_lsl_chunk_frame(
        mixed_factory,
        [[1e-6], [10.0], [512.0]],
        mixed_meta.channels,
        [10.0 + delta_lsl],
        sequence=2,
        arrival_mono_ns=live_base + 7_500_000,
        clock_state=LslChunkClockState(0.0012345, 10.0, live_base + 2_000_000, 1_000_000),
    )
    frame_replay = build_lsl_chunk_frame(
        mixed_factory,
        [[1e-6], [10.0], [512.0]],
        mixed_meta.channels,
        [10.0 + delta_lsl],
        sequence=2,
        arrival_mono_ns=replay_base + 7_500_000,
        clock_state=LslChunkClockState(0.0012345, 10.0, replay_base + 2_000_000, 1_000_000),
    )
    assert decoded_content_digest(frame_live) == decoded_content_digest(frame_replay)
