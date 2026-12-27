# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit Tests for LSL XML Metadata and Irregular Markers Inlet
"""Unit tests covering LSL ``<desc>`` XML parsing, modality/unit honesty,
shared LSL chunk frame construction, and irregular ``Markers`` ``EventFrame`` emission.
"""

from __future__ import annotations

import importlib.util
import sys
import threading
import time
from collections.abc import Callable
from typing import Any, cast

import pytest

from fluctara.contracts.frames import EventFrame, TimeOrigin, TimeRole
from fluctara.devices.bench.lsl_codec import REPLAY_HOST_BASE_NS
from fluctara.devices.errors import (
    STREAM_LOST_TRANSPORT_ERROR,
    LocalHardwareRuntimeRequiredError,
)
from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from fluctara.devices.neuro import lsl_markers
from fluctara.devices.neuro.lsl_frames import LslChunkClockState, build_lsl_chunk_frame
from fluctara.devices.neuro.lsl_markers import LslMarkersAdapter
from fluctara.devices.neuro.lsl_xml import (
    LSL_UNIT_NOT_DECLARED_QUALITY_CODE,
    LSL_UNIT_UNRECOGNISED_QUALITY_CODE,
    LSL_XML_FALLBACK_QUALITY_CODE,
    MAX_LSL_XML_BYTES,
    MAX_LSL_XML_DEPTH,
    LslXmlError,
    default_lsl_channels,
    extract_lsl_stream_metadata,
    parse_lsl_xml_document,
    resolve_lsl_channel_unit,
    resolve_lsl_modality_and_unit,
    sanitise_lsl_text,
    scale_lsl_channels,
    unit_warning_detail,
)


class _XmlInfo:
    """Minimal LSL stream info stub carrying an XML description string."""

    def __init__(self, xml: str) -> None:
        self._xml = xml

    def as_xml(self) -> str:
        return self._xml


class _StubStreamInfo:
    """Minimal LSL StreamInfo transport stub for offline error-path testing."""

    def __init__(
        self,
        *,
        stream_type: str = "Markers",
        name: str = "ExpMarkers",
        source_id: str = "exp-markers-1",
        nominal_srate: float = 0.0,
        channel_count: int = 1,
        xml: str = "",
    ) -> None:
        self._stream_type = stream_type
        self._name = name
        self._source_id = source_id
        self.nominal_srate_val = nominal_srate
        self._channel_count = channel_count
        self._xml = xml

    def type(self) -> str:
        return self._stream_type

    def name(self) -> str:
        return self._name

    def source_id(self) -> str:
        return self._source_id

    def nominal_srate(self) -> float:
        return self.nominal_srate_val

    def channel_count(self) -> int:
        return self._channel_count

    def as_xml(self) -> str:
        return self._xml


class _NoTimeCorrectionInlet:
    """Minimal inlet stub lacking ``time_correction``."""

    def __init__(self, stream_info: _StubStreamInfo) -> None:
        self._info = stream_info
        self.closed = False

    def info(self) -> _StubStreamInfo:
        return self._info

    def pull_chunk(self, timeout: float = 0.0) -> tuple[list[list[Any]], list[float]]:
        del timeout
        return ([], [])

    def close_stream(self) -> None:
        self.closed = True


class _StubInlet(_NoTimeCorrectionInlet):
    """Typed LSL inlet stub with configurable time_correction, pull_chunk, and close errors."""

    def __init__(
        self,
        stream_info: _StubStreamInfo,
        *,
        tc_fn: Callable[[float], float],
        pull_fn: Callable[[float], tuple[list[list[Any]], list[float]]] | None = None,
        close_error: Exception | None = None,
    ) -> None:
        super().__init__(stream_info)
        self._tc_fn = tc_fn
        self._pull_fn = pull_fn
        self.close_error = close_error

    def time_correction(self, timeout: float = 0.1) -> float:
        return self._tc_fn(timeout)

    def pull_chunk(self, timeout: float = 0.0) -> tuple[list[list[Any]], list[float]]:
        if self._pull_fn is not None:
            return self._pull_fn(timeout)
        return ([], [])

    def close_stream(self) -> None:
        self.closed = True
        if self.close_error is not None:
            raise self.close_error


class _StubPylsl:
    """Typed ``pylsl`` transport shim for deterministic error and timeout tests."""

    def __init__(
        self,
        streams: list[_StubStreamInfo],
        inlet_factory: Callable[[_StubStreamInfo], Any],
        local_clock_val: float = 100.0,
    ) -> None:
        self._streams = streams
        self._inlet_factory = inlet_factory
        self._local_clock_val = local_clock_val

    def resolve_streams(self, timeout: float = 1.0) -> list[_StubStreamInfo]:
        del timeout
        return list(self._streams)

    def StreamInlet(self, info: _StubStreamInfo, recover: bool = False) -> Any:
        del recover
        return self._inlet_factory(info)

    def local_clock(self) -> float:
        return self._local_clock_val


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


def test_extract_lsl_stream_metadata_full_fallbacks_and_scaling() -> None:
    """Parse rich ``<desc>`` XML channels, coordinates, duplicates, mismatches, and scaling."""
    xml = """
    <info>
      <desc>
        <manufacturer>BioLab</manufacturer>
        <model>Cap64</model>
        <channels>
          <provider>BioLab</provider>
          <channel>
            <label>Fp1</label><type>EEG</type><unit>V</unit>
            <location><X>10.5</X><Y>20.0</Y><Z>30.0</Z></location>
          </channel>
          <channel>
            <label>Fp1</label><type>EEG</type><unit>uV</unit>
            <location><x>1.0</x><y>2.0</y><z>3.0</z></location>
          </channel>
          <channel>
            <label>!!!</label><type>ECG</type><unit>mV</unit>
            <location><X>bad</X><Y>0</Y><Z>0</Z></location>
          </channel>
          <channel>
            <label>GSR1</label><type>GSR</type><unit>mS</unit>
            <location><X>nan</X><Y>0</Y><Z>0</Z></location>
          </channel>
          <channel>
            <label>Aux</label><type>Resp</type>
            <location><X>1</X></location>
          </channel>
        </channels>
      </desc>
    </info>
    """
    meta = extract_lsl_stream_metadata(
        _XmlInfo(xml),
        fallback_name="BioEEG",
        fallback_type="EEG",
        fallback_source_id="src-1",
        nominal_srate=256.0,
        channel_count=5,
    )
    assert meta.manufacturer == "BioLab"
    assert meta.model == "Cap64"
    assert meta.metadata_warning is None
    assert [c.channel_id for c in meta.channels] == ["fp1", "fp1.1", "ch_2", "gsr1", "aux"]
    assert meta.channels[0].scale_exponent == 6
    assert meta.channels[0].location_mm == (10.5, 20.0, 30.0)
    assert meta.channels[1].location_mm == (1.0, 2.0, 3.0)
    assert meta.channels[2].location_mm is None
    assert meta.channels[3].location_mm is None
    assert meta.channels[4].location_mm is None

    scaled = scale_lsl_channels([[1e-6, 2e-6], [5.0, 6.0]], meta.channels[:2])
    assert scaled[0] == pytest.approx([1.0, 2.0])
    assert scaled[1] == [5.0, 6.0]

    # Empty XML, unsafe DTD XML, channel count mismatch, and missing <desc>.
    meta_empty = extract_lsl_stream_metadata(
        _XmlInfo("   "),
        fallback_name="Plain",
        fallback_type="EEG",
        fallback_source_id="src",
        nominal_srate=250.0,
        channel_count=2,
    )
    assert meta_empty.metadata_warning is None
    assert [c.channel_id for c in meta_empty.channels] == ["lsl.channel.0", "lsl.channel.1"]

    meta_dtd = extract_lsl_stream_metadata(
        _XmlInfo("<!DOCTYPE x><info/>"),
        fallback_name="Unsafe",
        fallback_type="EEG",
        fallback_source_id="src",
        nominal_srate=250.0,
        channel_count=1,
    )
    assert meta_dtd.metadata_warning is not None
    assert "DTD or ENTITY" in meta_dtd.metadata_warning

    meta_mismatch = extract_lsl_stream_metadata(
        _XmlInfo(
            "<info><desc><channels><channel><label>A</label></channel></channels></desc></info>"
        ),
        fallback_name="Mismatch",
        fallback_type="EEG",
        fallback_source_id="src",
        nominal_srate=250.0,
        channel_count=3,
    )
    assert meta_mismatch.metadata_warning is not None
    assert "declared 1 channels" in meta_mismatch.metadata_warning

    meta_no_ch = extract_lsl_stream_metadata(
        _XmlInfo("<info><desc><manufacturer>Acme</manufacturer></desc></info>"),
        fallback_name="NoCh",
        fallback_type="EEG",
        fallback_source_id="src",
        nominal_srate=250.0,
        channel_count=2,
    )
    assert meta_no_ch.manufacturer == "Acme"
    assert meta_no_ch.metadata_warning is None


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
    mixed_meta = extract_lsl_stream_metadata(
        _XmlInfo(mixed_xml),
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


def test_lsl_markers_adapter_unit_branches(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cover ``LslMarkersAdapter`` guards, field mapping, clock sync, and transport loss."""
    with pytest.raises(ValueError, match="time_correction_interval_s"):
        LslMarkersAdapter(time_correction_interval_s=0.0)

    # Exercise all scalar, numeric-vector, mixed, and non-finite payload branches via public API.
    standalone = LslMarkersAdapter()
    assert standalone.build_marker_event(["stim_1"], None).fields["marker"].value == "stim_1"
    assert standalone.build_marker_event([""], None).fields["marker"].value == "empty"
    assert standalone.build_marker_event([True], None).fields["marker"].value is True
    assert standalone.build_marker_event([42], None).fields["marker"].value == 42
    assert standalone.build_marker_event([3.5], None).fields["marker"].value == 3.5
    assert standalone.build_marker_event([1, 2.5], None).fields["values"].value == [1.0, 2.5]
    assert standalone.build_marker_event(["a", 2], None).fields["ch1"].value == "2"
    with pytest.raises(ValueError, match="non-finite"):
        standalone.build_marker_event([float("nan")], None)
    with pytest.raises(ValueError, match="non-finite"):
        standalone.build_marker_event([1.0, float("inf")], None)

    # Hosted production profile refusal
    monkeypatch.setattr(lsl_markers, "local_hardware_transports_enabled", lambda: False)
    with pytest.raises(LocalHardwareRuntimeRequiredError):
        LslMarkersAdapter().connect()
    monkeypatch.setattr(lsl_markers, "local_hardware_transports_enabled", lambda: True)

    # Not installed / not connected guards
    monkeypatch.setattr(lsl_markers, "HAS_PYLSL", False)
    adapter_no_lsl = LslMarkersAdapter()
    with pytest.raises(RuntimeError, match="pylsl not installed"):
        adapter_no_lsl.connect()
    with pytest.raises(RuntimeError, match="Not connected"):
        adapter_no_lsl.start_stream(lambda _ev: None)
    adapter_no_lsl.disconnect()

    stream_info = _StubStreamInfo(
        nominal_srate=-5.0,
        xml="<!DOCTYPE bad><info/>",
    )

    # Exercise missing time_correction attribute and TimeoutError via public connect().
    no_tc_info = _StubStreamInfo(nominal_srate=0.0)
    monkeypatch.setattr(
        lsl_markers,
        "pylsl",
        _StubPylsl([no_tc_info], lambda s: _NoTimeCorrectionInlet(s)),
        raising=False,
    )
    monkeypatch.setattr(lsl_markers, "HAS_PYLSL", True)
    adapter_no_tc = LslMarkersAdapter(name="ExpMarkers")
    adapter_no_tc.connect()
    ev_no_tc = adapter_no_tc.build_marker_event(["cue"], 100.0, arrival_mono_ns=5_000)
    assert ev_no_tc.time.role is TimeRole.HOST_RECEIVE
    assert any(q.code == "lsl_source_clock_unverified" for q in ev_no_tc.quality)
    adapter_no_tc.disconnect()

    def _raise_timeout(timeout: float) -> float:
        del timeout
        raise TimeoutError("timeout")

    monkeypatch.setattr(
        lsl_markers,
        "pylsl",
        _StubPylsl([no_tc_info], lambda s: _StubInlet(s, tc_fn=_raise_timeout)),
        raising=False,
    )
    adapter_to = LslMarkersAdapter(name="ExpMarkers")
    adapter_to.connect()
    ev_to = adapter_to.build_marker_event(["cue"], 100.0, arrival_mono_ns=5_000)
    assert ev_to.time.role is TimeRole.HOST_RECEIVE
    adapter_to.disconnect()

    # Exercise missing stream, invalid nominal_srate, XML warning, quiet poll,
    # step-offset time_correction refresh, and transport loss.
    tc_calls = 0

    def _step_tc(timeout: float) -> float:
        nonlocal tc_calls
        del timeout
        tc_calls += 1
        return 0.005 + 0.002 * (tc_calls - 1)

    poll_calls = 0

    def _pull_chunk(timeout: float = 0.0) -> tuple[list[list[Any]], list[float]]:
        nonlocal poll_calls
        del timeout
        poll_calls += 1
        if poll_calls == 1:
            time.sleep(0.012)
            return ([], [])
        if poll_calls == 2:
            return ([[], ["go"]], [100.0, 100.01])
        raise OSError("marker source vanished")

    current_inlet: list[_StubInlet] = []

    def _make_step_inlet(s: _StubStreamInfo) -> _StubInlet:
        inlet = _StubInlet(s, tc_fn=_step_tc, pull_fn=_pull_chunk)
        current_inlet.append(inlet)
        return inlet

    monkeypatch.setattr(
        lsl_markers,
        "pylsl",
        _StubPylsl([stream_info], _make_step_inlet),
        raising=False,
    )

    with pytest.raises(RuntimeError, match="no LSL marker stream found"):
        LslMarkersAdapter(name="Missing").connect()
    with pytest.raises(RuntimeError, match="invalid nominal_srate"):
        LslMarkersAdapter(name="ExpMarkers").connect()

    stream_info.nominal_srate_val = 0.0
    adapter = LslMarkersAdapter(name="ExpMarkers", time_correction_interval_s=0.005)
    adapter.connect()
    assert adapter.is_connected is True
    assert adapter.metadata is not None
    assert adapter.stream_id == "lsl.markers:ExpMarkers"

    events: list[EventFrame] = []
    lost = threading.Event()
    lost_reasons: list[str] = []

    def _on_lost(reason: str) -> None:
        lost_reasons.append(reason)
        lost.set()

    adapter.start_stream(events.append, _on_lost)
    assert lost.wait(120.0)
    assert lost_reasons == [STREAM_LOST_TRANSPORT_ERROR]
    assert adapter.lost_reason == STREAM_LOST_TRANSPORT_ERROR
    assert adapter.events_received == 1
    assert adapter.is_streaming is False
    assert events[0].time.role is TimeRole.EXPERIMENT_CORRECTED
    assert events[0].time.origin is TimeOrigin.CORRECTED_ESTIMATE
    assert events[0].time.uncertainty_ns is not None and events[0].time.uncertainty_ns >= 3_000_000
    assert events[0].fields["marker"].value == "go"
    assert any(q.code == LSL_XML_FALLBACK_QUALITY_CODE for q in events[0].quality)

    # Exercise unverified clock event build directly and close_stream error after stream loss.
    unverified = adapter.build_marker_event(["cue"], None, arrival_mono_ns=5_000)
    assert unverified.time.role is TimeRole.HOST_RECEIVE
    assert unverified.time.origin is TimeOrigin.HOST_OBSERVED
    assert any(q.code == "lsl_source_clock_unverified" for q in unverified.quality)

    current_inlet[-1].close_error = OSError("already dead")
    adapter.disconnect()

    # Exercise connect(name=None), NaN time_correction, stop_stream from on_lost,
    # and transport error with on_lost=None.
    def _nan_tc(timeout: float) -> float:
        del timeout
        return float("nan")

    def _dead_pull(timeout: float) -> tuple[list[list[Any]], list[float]]:
        del timeout
        raise OSError("dead")

    monkeypatch.setattr(
        lsl_markers,
        "pylsl",
        _StubPylsl(
            [stream_info],
            lambda s: _StubInlet(s, tc_fn=_nan_tc, pull_fn=_dead_pull),
        ),
        raising=False,
    )
    adapter2 = LslMarkersAdapter(name=None)
    adapter2.connect()
    done_in_cb = threading.Event()

    def _on_lost_stop(_reason: str) -> None:
        adapter2.stop_stream()
        done_in_cb.set()

    adapter2.start_stream(lambda _ev: None, _on_lost_stop)
    assert done_in_cb.wait(120.0)
    adapter2.disconnect()

    adapter3 = LslMarkersAdapter(name="ExpMarkers")
    adapter3.connect()
    adapter3.start_stream(lambda _ev: None, None)
    deadline = time.monotonic() + 120
    while adapter3.lost_reason is None and time.monotonic() < deadline:
        time.sleep(0.01)
    assert adapter3.lost_reason == STREAM_LOST_TRANSPORT_ERROR
    adapter3.disconnect()

    # Exercise optional pylsl ImportError fallback without mutating live lsl_markers module.
    saved_pylsl = sys.modules.get("pylsl")
    assert lsl_markers.__file__ is not None
    spec = importlib.util.spec_from_file_location(
        "_test_lsl_markers_no_pylsl", lsl_markers.__file__
    )
    assert spec is not None and spec.loader is not None
    isolated_mod = importlib.util.module_from_spec(spec)
    sys.modules["pylsl"] = cast(Any, None)
    try:
        spec.loader.exec_module(isolated_mod)
    finally:
        if saved_pylsl is not None:
            sys.modules["pylsl"] = saved_pylsl
        else:
            sys.modules.pop("pylsl", None)
    assert isolated_mod.HAS_PYLSL is False
