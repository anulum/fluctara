# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Universal Sensor Projector and Sensor Bus Router Unit Tests
"""Unit and polyglot parity tests for causal ``fluctara.frame.v1`` projection."""

from __future__ import annotations

import math
from importlib.util import find_spec
from typing import Any, Literal

import pytest

from fluctara.contracts.frames import (
    ChannelDescriptor,
    MissingSpan,
    PrivacyClass,
    QualityAnnotation,
    QualitySeverity,
    SampleLayout,
    SamplePayload,
    SamplingRate,
    SignalFrame,
    SourceIdentity,
    TimeOrigin,
    TimePoint,
    TimeRole,
)
from fluctara.devices.frames import (
    SignalChannel,
    SignalFrameFactory,
    signal_frame_to_device_data,
)
from fluctara.devices.sensor_projector import (
    ChannelProjectionConfig,
    ReferenceSensorProjector,
    SensorBusRouter,
    SensorProjectorBridge,
    SensorProjectorRefusalError,
)
from fluctara.scpn.bridge import CompiledKuramotoBridge
from fluctara.scpn.kuramoto_compiler import KuramotoProtocolCompiler


def _frame(
    stream_id: str = "eeg.alpha",
    seq: int = 1,
    num_hz: int = 250,
    den: int = 1,
    uncertainty_ns: int = 500_000,
    layout: SampleLayout = SampleLayout.CHANNEL_MAJOR,
    channels: list[ChannelDescriptor] | None = None,
    encoding: Literal["float32", "float64", "int16", "int32"] = "float64",
    values: list[int | float] | None = None,
    missing: list[MissingSpan] | None = None,
    quality: list[QualityAnnotation] | None = None,
) -> SignalFrame:
    ch_list = channels or [
        ChannelDescriptor(index=0, channel_id="pz", measure_id="eeg.alpha", unit_ucum="uV")
    ]
    vals = (
        values
        if values is not None
        else [20.0 * math.cos(math.tau * 10.0 * n / 250.0) for n in range(250)]
    )
    sample_count = len(vals) // len(ch_list)
    return SignalFrame(
        schema="fluctara.frame.v1",
        frame_type="signal",
        frame_id=f"{stream_id}:{seq}",
        stream_id=stream_id,
        source=SourceIdentity(
            source_id=f"src-{stream_id}",
            source_kind="sensor.generic",
            simulated=True,
        ),
        time=TimePoint(
            schema="fluctara.scientific-time.v1",
            role=TimeRole.SYNTHETIC_SIMULATION,
            origin=TimeOrigin.SYNTHETIC,
            domain_id=f"simulation:{stream_id}",
            epoch_id="ep-1",
            ticks=seq * 100_000_000,
            sequence=seq,
            uncertainty_ns=uncertainty_ns,
        ),
        privacy_class=PrivacyClass.HEALTH,
        authorization_refs=[],
        quality=quality or [],
        calibration_refs=[],
        transformation_refs=[],
        sampling_rate=SamplingRate(numerator_hz=num_hz, denominator=den),
        sample_count=sample_count,
        layout=layout,
        channels=ch_list,
        samples=SamplePayload(encoding=encoding, values=vals),
        missing=missing or [],
    )


def test_config_validation() -> None:
    """Configuration validation rejects booleans, non-finite values, and out-of-range bounds."""
    ChannelProjectionConfig(mode="auto", center_hz=10.0, kuramoto_obs_idx=0).validate()
    for bad_hz in (True, 0.0, -5.0, 2001.0, math.nan):
        with pytest.raises(SensorProjectorRefusalError, match="center_hz"):
            ChannelProjectionConfig(center_hz=bad_hz).validate()
    for bad_lat in (True, -0.1, 10.1, math.inf):
        with pytest.raises(SensorProjectorRefusalError, match="transport_latency_s"):
            ChannelProjectionConfig(transport_latency_s=bad_lat).validate()
    for bad_jit in (False, -0.1, 10.1, math.nan):
        with pytest.raises(SensorProjectorRefusalError, match="transport_jitter_s"):
            ChannelProjectionConfig(transport_jitter_s=bad_jit).validate()


@pytest.mark.parametrize("bad_mode", ["fft_magic", None, 1])
def test_invalid_estimator_mode(bad_mode: Any) -> None:
    """The public configuration refuses unknown and non-text modes."""
    with pytest.raises(SensorProjectorRefusalError, match="mode must be"):
        ChannelProjectionConfig(mode=bad_mode).validate()


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("ibi", "interval_beat_to_phase"),
        ("IBI", "interval_beat_to_phase"),
        ("AUTO", "interval_beat_to_phase"),
        ("Interval_Beat_To_Phase", "interval_beat_to_phase"),
        ("PLL", "causal_quadrature_pll"),
        ("Causal_Quadrature_PLL", "causal_quadrature_pll"),
    ],
)
@pytest.mark.parametrize("prefer_rust", [False, True], ids=["reference", "automatic"])
def test_estimator_mode_selects_the_same_signal_path(
    mode: Any, expected: Any, prefer_rust: bool
) -> None:
    """An accepted spelling selects the same estimator and observations as its full name."""
    frame = _frame(
        stream_id="rr",
        channels=[
            ChannelDescriptor(index=0, channel_id="beat", measure_id="cardiac.rr", unit_ucum="ms")
        ],
        values=[800.0, 800.0, 800.0],
    )
    outputs = []
    for spelling in (mode, expected):
        bridge = SensorProjectorBridge(prefer_rust=prefer_rust)
        bridge.configure_channel(
            "rr", 0, ChannelProjectionConfig(mode=spelling, kuramoto_obs_idx=4)
        )
        outputs.append(bridge.ingest_frame(frame))
    assert outputs[0] == outputs[1]
    channel = outputs[0]["channels"][0]
    assert channel["resolved_mode"] == expected
    if expected == "interval_beat_to_phase":
        assert channel["phase_rad"] == 0.0
        assert channel["omega_rad_s"] == pytest.approx(math.tau / 0.8)


def test_phase_stays_in_one_turn_across_the_origin() -> None:
    """Coast one missing sample through the point where the DC correction cancels the phase."""
    frame = _frame(values=[0.0], missing=[MissingSpan(offset=0, length=1, reason="gap")])
    # At 250 Hz the oscillator and DC phase lead cancel near this carrier.
    crossing_hz = 1.9873677855050662
    phases = []
    for offset in (-1e-12, 0.0, 1e-12):
        projector = ReferenceSensorProjector()
        projector.configure_channel(
            frame.stream_id, 0, ChannelProjectionConfig(center_hz=crossing_hz + offset)
        )
        phase = projector.ingest_frame(frame)["channels"][0]["phase_rad"]
        assert 0.0 <= phase < math.tau
        phases.append(phase)
    assert math.tau - 1e-12 < phases[0]
    assert phases[1] == pytest.approx(0.0, abs=1e-15)
    assert 0.0 < phases[2] < 1e-12


def test_nominal_center_inference_across_all_modalities() -> None:
    """Open measure_id strings map to physically appropriate nominal carrier bands."""
    cases = [
        ("autonomic.respiration", 0.10),
        ("cardiac.ppg", 1.20),
        ("eeg.delta_sws", 1.00),
        ("eeg.theta", 6.00),
        ("eeg.smr", 14.00),
        ("eeg.beta", 20.00),
        ("eeg.gamma", 40.00),
        ("somatic.emg", 60.00),
        ("anulum.custom_field_sensor", 10.00),
    ]
    for measure_id, expected in cases:
        descriptor = ChannelDescriptor(
            index=0, channel_id="sensor", measure_id=measure_id, unit_ucum="1"
        )
        frame = _frame(channels=[descriptor], values=[1.0])
        projected = ReferenceSensorProjector().ingest_frame(frame)
        assert projected["channels"][0]["omega_rad_s"] == math.tau * expected


def test_modality_aware_frame_projection_for_eeg_and_ibi() -> None:
    """signal_frame_to_device_data separates neural potentials from cardiac RR intervals."""
    rr_s_frame = SignalFrameFactory(
        stream_id="ble.rr",
        source_id="polar-1",
        source_kind="wearable.ble",
        channels=[SignalChannel("rr", "cardiac.ibi", "s")],
        sample_rate_hz=1,
        epoch_id="ep-1",
        simulated=True,
    ).build([[0.10, 0.82, 0.85]], ticks=100, sequence=1)
    projected_rr = signal_frame_to_device_data(rr_s_frame)
    assert projected_rr["eeg_channels"] == []
    assert projected_rr["hr_rr_ms"] == pytest.approx(850.0)
    assert projected_rr["rr_intervals_ms"] == [pytest.approx(820.0), pytest.approx(850.0)]

    eda_frame = SignalFrameFactory(
        stream_id="eda.stream",
        source_id="ring-1",
        source_kind="wearable.eda",
        channels=[SignalChannel("eda", "autonomic.eda", "uS")],
        sample_rate_hz=10,
        epoch_id="ep-1",
        simulated=False,
    ).build([[4.1, 4.2]], ticks=100, sequence=1)
    projected_eda = signal_frame_to_device_data(eda_frame)
    assert projected_eda["eeg_channels"] == []
    assert "hr_rr_ms" not in projected_eda


@pytest.mark.parametrize("prefer_rust", [False, True], ids=["reference", "compiled"])
def test_router_keeps_unconfigured_ancillary_channels_out_of_phase_projection(
    prefer_rust: bool,
) -> None:
    """Keep measured and explicitly configured channels at their original indices."""
    projector = SensorProjectorBridge(prefer_rust=prefer_rust)
    if prefer_rust and not projector.has_rust:
        pytest.skip("compiled sensor projector is unavailable")
    router = SensorBusRouter(projector=projector)
    descriptors = [
        ("impedance", "electrode.impedance", "kOhm"),
        ("eeg", "eeg.potential", "uV"),
        ("charge", "device.battery_charge", "%"),
        ("marker", "event.marker", "1"),
        ("level", "device.battery_level", "%"),
        ("custom", "anulum.custom_field_sensor", "1"),
        ("aux", "exg.auxiliary", "uV"),
        ("optics", "optical.count", "1"),
    ]
    channels = [
        ChannelDescriptor(index=index, channel_id=name, measure_id=measure, unit_ucum=unit)
        for index, (name, measure, unit) in enumerate(descriptors)
    ]
    values = [
        value
        for index in range(250)
        for value in (
            0.0,
            20.0 * math.cos(math.tau * 10.0 * index / 250),
            80.0,
            1.0,
            80.0,
            20.0 * math.cos(math.tau * 10.0 * index / 250 + 0.4),
            33.0,
            400.0,
        )
    ]
    frame = _frame(channels=channels, values=values, layout=SampleLayout.SAMPLE_MAJOR)

    result = router.project_admitted_frame(frame)
    assert [channel["channel_index"] for channel in result["channels"]] == [1, 5]
    assert result["channels"][0]["amplitude"] > 1.0
    assert len(frame.channels) == len(descriptors)
    assert router.summary()["streams"][frame.stream_id] == result["channels"]

    router.configure_channel(frame.stream_id, 0, ChannelProjectionConfig(center_hz=1.0))
    result = router.project_admitted_frame(frame)
    assert [channel["channel_index"] for channel in result["channels"]] == [0, 1, 5]

    before = projector.empirical_shrinkage_pairs()
    assert before
    channels[5] = ChannelDescriptor(
        index=5, channel_id="extra-marker", measure_id="event.marker", unit_ucum="1"
    )
    updated = _frame(seq=2, channels=channels, values=values, layout=SampleLayout.SAMPLE_MAJOR)
    result = router.project_admitted_frame(updated)
    assert [channel["channel_index"] for channel in result["channels"]] == [0, 1]
    assert projector.empirical_shrinkage_pairs() == before


def test_reference_projector_pll_ibi_layouts_missing_quality_and_shrinkage() -> None:
    """ReferenceSensorProjector tracks phase, gates tiers, handles gaps, and computes wPLI."""
    proj = ReferenceSensorProjector()
    with pytest.raises(SensorProjectorRefusalError, match="stream_id"):
        proj.configure_channel("", 0, ChannelProjectionConfig())
    with pytest.raises(SensorProjectorRefusalError, match="channel_index"):
        proj.configure_channel("s", True, ChannelProjectionConfig())
    with pytest.raises(SensorProjectorRefusalError, match="invalid signal frame"):
        proj.ingest_frame_json("{broken")

    # Configure both an active stream and an unstreamed slot to exercise both unplug branches.
    proj.configure_channel(
        "eeg.bus",
        0,
        ChannelProjectionConfig(
            mode="causal_quadrature_pll",
            center_hz=10.0,
            transport_latency_s=0.003,
            transport_jitter_s=0.001,
            kuramoto_obs_idx=1,
        ),
    )
    proj.configure_channel(
        "eeg.bus",
        9,
        ChannelProjectionConfig(kuramoto_obs_idx=9),
    )

    # 2-channel SampleMajor 250 Hz frame with phase offset -0.5 rad between ch0 and ch1
    interleaved: list[float] = []
    for n in range(250):
        t = n / 250.0
        interleaved.append(25.0 * math.cos(math.tau * 10.0 * t + 0.8))
        interleaved.append(20.0 * math.cos(math.tau * 10.0 * t + 0.3))
    frame_ok = _frame(
        stream_id="eeg.bus",
        seq=1,
        layout=SampleLayout.SAMPLE_MAJOR,
        channels=[
            ChannelDescriptor(index=0, channel_id="c0", measure_id="eeg.alpha", unit_ucum="uV"),
            ChannelDescriptor(index=1, channel_id="c1", measure_id="eeg.alpha", unit_ucum="uV"),
        ],
        values=interleaved,
        missing=[MissingSpan(offset=10, length=1, reason="dropout")],
        quality=[
            QualityAnnotation(code="note", severity=QualitySeverity.INFORMATION, channel_index=0),
            QualityAnnotation(code="imp", severity=QualitySeverity.WARNING, channel_index=1),
        ],
    )
    res_json = proj.ingest_frame_json(frame_ok.model_dump_json(by_alias=True))
    assert res_json["channels"][0]["tier"] == "tier1_sub_cycle_phase_lock"
    assert res_json["channels"][0]["quality"] > res_json["channels"][1]["quality"]
    assert res_json["kuramoto_updates"][0][0] == 1
    assert res_json["kuramoto_updates"][0][3] > 0.5

    # High clock uncertainty -> Tier 2 macro control (kuramoto_obs quality gated to 0.0)
    frame_t2 = _frame(
        stream_id="eeg.bus",
        seq=2,
        uncertainty_ns=25_000_000,
        layout=SampleLayout.SAMPLE_MAJOR,
        channels=frame_ok.channels,
        values=interleaved,
    )
    res_t2 = proj.ingest_frame(frame_t2)
    assert res_t2["channels"][0]["tier"] == "tier2_macro_control"
    assert res_t2["kuramoto_updates"][0][3] == 0.0

    # Zero-amplitude flatline -> sig_gate = 0 -> inactive
    flat_res = proj.ingest_frame(_frame(stream_id="flat.s", values=[0.0] * 50))
    assert flat_res["channels"][0]["tier"] == "inactive"
    assert flat_res["channels"][0]["quality"] == 0.0

    # Invalid quality annotation -> quality = 0.0
    inv_res = proj.ingest_frame(
        _frame(
            stream_id="inv.s",
            quality=[QualityAnnotation(code="off", severity=QualitySeverity.INVALID)],
        )
    )
    assert inv_res["channels"][0]["quality"] == 0.0

    # 1 Hz IBI stream in seconds with missing sample and out-of-range sample
    ibi_frame = _frame(
        stream_id="aaa.ibi",
        num_hz=1,
        den=1,
        channels=[
            ChannelDescriptor(index=0, channel_id="rr", measure_id="cardiac.rr", unit_ucum="s")
        ],
        values=[0.05, 1.0, 1.02, 0.99],
        missing=[MissingSpan(offset=3, length=1, reason="missed_beat")],
    )
    ibi_res = proj.ingest_frame(ibi_frame)
    assert ibi_res["channels"][0]["resolved_mode"] == "interval_beat_to_phase"
    assert ibi_res["channels"][0]["amplitude"] == pytest.approx(1020.0)

    # Identical-phase channels yield wpli == 0.0 (zero imaginary cross-spectrum)
    sync_vals = [10.0 * math.cos(math.tau * 10.0 * n / 250.0) for n in range(100)] * 2
    proj.ingest_frame(
        _frame(
            stream_id="sync.pair",
            channels=[
                ChannelDescriptor(index=0, channel_id="a", measure_id="eeg", unit_ucum="uV"),
                ChannelDescriptor(index=1, channel_id="b", measure_id="eeg", unit_ucum="uV"),
            ],
            values=sync_vals,
        )
    )

    pairs = proj.empirical_shrinkage_pairs()
    eeg_pair = next(p for p in pairs if p["src_key"] == "eeg.bus:0" and p["dst_key"] == "eeg.bus:1")
    assert eeg_pair["plv"] > 0.9
    assert eeg_pair["wpli"] > 0.9
    sync_pair = next(p for p in pairs if p["src_key"] == "sync.pair:0")
    assert sync_pair["plv"] == pytest.approx(1.0)
    assert sync_pair["wpli"] == 0.0

    # Unplug returns zero-quality updates for both active (1) and configured-only (9) slots
    detached = proj.unplug_stream("eeg.bus")
    assert [u[0] for u in detached] == [1, 9]
    assert all(u[3] == 0.0 for u in detached)

    proj.reset()
    assert proj.active_stream_count() == 0
    assert proj.empirical_shrinkage_pairs() == []


@pytest.mark.parametrize("prefer_rust", [False, True], ids=["reference", "automatic"])
def test_stream_admission_at_capacity_and_rate_limits(prefer_rust: bool) -> None:
    """Rate refusals preserve capacity and existing streams can continue at the limit."""
    projector = SensorProjectorBridge(prefer_rust=prefer_rust)
    for numerator, denominator in ((1, 2), (4001, 1)):
        invalid = _frame(stream_id="outside", num_hz=numerator, den=denominator, values=[1.0, 2.0])
        with pytest.raises(SensorProjectorRefusalError, match="outside supported"):
            projector.ingest_frame(invalid)
        assert projector.active_stream_count() == 0

    for idx in range(64):
        rate = 4000 if idx % 2 else 1
        frame = _frame(stream_id=f"s{idx}", num_hz=rate, values=[1.0, 2.0])
        assert projector.ingest_frame(frame)["sample_rate_hz"] == rate
    assert projector.active_stream_count() == 64
    with pytest.raises(SensorProjectorRefusalError, match="outside supported"):
        projector.ingest_frame(_frame(stream_id="s64", num_hz=4001, values=[0.0]))
    newcomer = _frame(stream_id="s64", values=[1.0, 2.0])
    with pytest.raises(SensorProjectorRefusalError, match="capacity"):
        projector.ingest_frame(newcomer)
    assert projector.active_stream_count() == 64
    continued = _frame(stream_id="s0", num_hz=1, seq=2, values=[3.0, 4.0])
    assert projector.ingest_frame(continued)["frame_id"] == continued.frame_id
    assert projector.active_stream_count() == 64
    projector.unplug_stream("s11")
    assert projector.active_stream_count() == 63
    assert projector.ingest_frame(newcomer)["stream_id"] == newcomer.stream_id
    assert projector.active_stream_count() == 64


def test_stream_capacity_rate_bounds_and_shrinkage_pair_cap() -> None:
    """Projector enforces [1, 4000] Hz, 64-stream ceiling, and 512-pair shrinkage cap."""
    proj = ReferenceSensorProjector()
    with pytest.raises(SensorProjectorRefusalError, match="outside supported"):
        proj.ingest_frame(_frame(stream_id="slow", num_hz=1, den=2, values=[1.0, 2.0]))
    with pytest.raises(SensorProjectorRefusalError, match="outside supported"):
        proj.ingest_frame(_frame(stream_id="fast", num_hz=4001, den=1, values=[1.0, 2.0]))

    # Multi-channel frame with 34 active channels -> C(34, 2) = 561 pairs > 512 cap
    chans = [
        ChannelDescriptor(index=i, channel_id=f"c{i}", measure_id="eeg.alpha", unit_ucum="uV")
        for i in range(34)
    ]
    base = [15.0 * math.cos(math.tau * 10.0 * n / 100.0) for n in range(100)]
    proj.ingest_frame(_frame(stream_id="s0", num_hz=100, channels=chans, values=base * 34))
    proj.ingest_frame(_frame(stream_id="s0", seq=2, num_hz=100, channels=chans, values=base * 34))
    assert len(proj.empirical_shrinkage_pairs()) == 512

    for idx in range(1, 64):
        proj.ingest_frame(_frame(stream_id=f"s{idx}", num_hz=100, values=base))
    assert proj.active_stream_count() == 64
    with pytest.raises(SensorProjectorRefusalError, match="capacity"):
        proj.ingest_frame(_frame(stream_id="s64", num_hz=100, values=base))


@pytest.mark.parametrize("prefer_rust", [False, True], ids=["reference", "automatic"])
@pytest.mark.parametrize("bad_index", [True, -1, 65536, 0.0, 1.5, "2", None])
def test_projector_rejects_invalid_indices(prefer_rust: bool, bad_index: Any) -> None:
    """Reject invalid channel indices before they reach the active projector."""
    bridge = SensorProjectorBridge(prefer_rust=prefer_rust)
    with pytest.raises(SensorProjectorRefusalError, match="channel_index"):
        bridge.configure_channel("eeg", bad_index, ChannelProjectionConfig())
    assert bridge.active_stream_count() == 0


@pytest.mark.parametrize("bad_slot", [True, -1, 64, 0.0, 1.5, "2"])
def test_observation_slot_requires_an_integer(bad_slot: Any) -> None:
    """Do not coerce a real value or a string into a Kuramoto slot."""
    with pytest.raises(SensorProjectorRefusalError, match="kuramoto_obs_idx"):
        ChannelProjectionConfig(kuramoto_obs_idx=bad_slot).validate()


@pytest.mark.parametrize("prefer_rust", [False, True], ids=["reference", "automatic"])
def test_bridge_stream_identity_refusals_unplug_and_reset(prefer_rust: bool) -> None:
    """Each installed projector preserves the frame identity and sends the last phase on unplug."""
    bridge = SensorProjectorBridge(prefer_rust=prefer_rust)
    native = prefer_rust and find_spec("fluctara_engine") is not None
    assert bridge.has_rust is native
    assert bridge.backend_name == (
        "rust-sensor-projector-v1" if native else "python-reference-sensor-projector-v1"
    )
    config = ChannelProjectionConfig(center_hz=10.0, transport_latency_s=0.003, kuramoto_obs_idx=63)
    for invalid in ("", "bad\x7fstream", "a" * 129):
        with pytest.raises(SensorProjectorRefusalError, match="stream_id"):
            bridge.configure_channel(invalid, 0, config)
    with pytest.raises(SensorProjectorRefusalError, match="outside supported"):
        bridge.ingest_frame(_frame(stream_id="fast", num_hz=4001, values=[0.0]))
    assert bridge.active_stream_count() == 0

    bridge.configure_channel("sensor", 65535, config)
    bridge.configure_channel("eeg", 0, config)
    frame = _frame(stream_id="eeg", seq=42)
    result = bridge.ingest_frame(frame)
    assert result["stream_id"] == frame.stream_id
    assert result["frame_id"] == frame.frame_id
    channel = result["channels"][0]
    assert channel["stream_id"] == frame.stream_id
    assert channel["amplitude"] > 1.0
    assert channel["quality"] > 0.0
    assert bridge.active_stream_count() == 1
    assert bridge.empirical_shrinkage_pairs() == []
    assert bridge.unplug_stream("eeg") == [
        (63, channel["phase_rad"], channel["omega_rad_s"], 0.0, 0.003)
    ]
    assert bridge.active_stream_count() == 0
    bridge.ingest_frame(_frame(stream_id="eeg", seq=43))
    assert bridge.active_stream_count() == 1
    bridge.reset()
    assert bridge.active_stream_count() == 0
    assert bridge.empirical_shrinkage_pairs() == []


def test_rust_vs_python_exact_numerical_parity_and_router_kuramoto_coupling() -> None:
    """Compiled RustSensorProjector outputs match ReferenceSensorProjector to < 1e-13."""
    rust_b = SensorProjectorBridge()
    if rust_b.has_rust:
        py_b = SensorProjectorBridge(prefer_rust=False)
        cfg = ChannelProjectionConfig(
            mode="causal_quadrature_pll",
            center_hz=10.0,
            transport_latency_s=0.004,
            transport_jitter_s=0.001,
            kuramoto_obs_idx=0,
        )
        rust_b.configure_channel("eeg.parity", 0, cfg)
        py_b.configure_channel("eeg.parity", 0, cfg)
        frame = _frame(
            stream_id="eeg.parity",
            channels=[
                ChannelDescriptor(index=0, channel_id="c0", measure_id="eeg.alpha", unit_ucum="uV"),
                ChannelDescriptor(index=1, channel_id="c1", measure_id="eeg.theta", unit_ucum="uV"),
            ],
            layout=SampleLayout.SAMPLE_MAJOR,
            values=[
                v
                for n in range(200)
                for v in (
                    20.0 * math.cos(math.tau * 10.0 * n / 250.0 + 0.4),
                    15.0 * math.cos(math.tau * 6.0 * n / 250.0 - 0.2),
                )
            ],
            missing=[MissingSpan(offset=20, length=4, reason="gap")],
        )
        r_out = rust_b.ingest_frame(frame)
        p_out = py_b.ingest_frame(frame)
        for r_ch, p_ch in zip(r_out["channels"], p_out["channels"], strict=True):
            assert r_ch["tier"] == p_ch["tier"]
            assert abs(r_ch["phase_rad"] - p_ch["phase_rad"]) < 1.0e-13
            assert abs(r_ch["amplitude"] - p_ch["amplitude"]) < 1.0e-12
            assert abs(r_ch["omega_rad_s"] - p_ch["omega_rad_s"]) < 1.0e-12
            assert abs(r_ch["quality"] - p_ch["quality"]) < 1.0e-13
        r_pairs = rust_b.empirical_shrinkage_pairs()
        p_pairs = py_b.empirical_shrinkage_pairs()
        assert len(r_pairs) == len(p_pairs) == 1
        assert abs(r_pairs[0]["plv"] - p_pairs[0]["plv"]) < 1.0e-13
        assert abs(r_pairs[0]["wpli"] - p_pairs[0]["wpli"]) < 1.0e-13

    # SensorBusRouter live Kuramoto H_ik injection, hold, unplug, and reset
    artifact = KuramotoProtocolCompiler.compile(objective="phase_synchronisation", seed=7)
    kuramoto = CompiledKuramotoBridge(artifact)
    router = SensorBusRouter(projector=SensorProjectorBridge(prefer_rust=False))
    router.configure_channel(
        "detached.pre",
        0,
        ChannelProjectionConfig(center_hz=10.0, kuramoto_obs_idx=0),
    )
    router.project_admitted_frame(_frame(stream_id="detached.pre"))
    router.hold_stream("detached.pre")
    router.unplug_stream("detached.pre")
    router.reset()  # reset without attached kuramoto
    router.attach_kuramoto(kuramoto)
    router.reset()  # reset with attached kuramoto
    assert router.has_kuramoto is True

    empty_router = SensorBusRouter(projector=SensorProjectorBridge(prefer_rust=False))
    empty_router.attach_kuramoto(kuramoto)
    empty_router.configure_channel(
        "eeg.unmapped",
        0,
        ChannelProjectionConfig(center_hz=10.0, kuramoto_obs_idx=None),
    )
    empty_router.project_admitted_frame(_frame(stream_id="eeg.unmapped"))
    assert empty_router.hold_stream("eeg.unmapped") == []
    empty_router.reset()
    assert empty_router.summary()["streams"] == {}

    # Stream bound solely to an out-of-range Kuramoto slot exercises empty bounded list
    router.configure_channel(
        "oob.only",
        0,
        ChannelProjectionConfig(center_hz=10.0, kuramoto_obs_idx=63),
    )
    router.hold_stream("oob.only")

    router.configure_channel(
        "eeg.live",
        0,
        ChannelProjectionConfig(center_hz=10.0, transport_latency_s=0.002, kuramoto_obs_idx=0),
    )
    # Out-of-range obs_idx (>= observation_channel_count) is filtered safely without raising
    router.configure_channel(
        "eeg.live",
        1,
        ChannelProjectionConfig(center_hz=10.0, kuramoto_obs_idx=63),
    )
    two_ch = _frame(
        stream_id="eeg.live",
        channels=[
            ChannelDescriptor(index=0, channel_id="c0", measure_id="eeg.alpha", unit_ucum="uV"),
            ChannelDescriptor(index=1, channel_id="c1", measure_id="eeg.alpha", unit_ucum="uV"),
        ],
        values=[25.0 * math.cos(math.tau * 10.0 * n / 250.0) for n in range(250)] * 2,
    )
    router.project_admitted_frame(two_ch)
    assert kuramoto.snapshot()["active_observations"] == 1
    summary = router.summary()
    assert summary["active_stream_count"] == 1
    assert summary["has_kuramoto"] is True
    assert "eeg.live" in summary["streams"]

    router.hold_stream("eeg.live")
    assert kuramoto.snapshot()["active_observations"] == 0

    router.project_admitted_frame(two_ch)
    assert kuramoto.snapshot()["active_observations"] == 1

    router.unplug_stream("eeg.live")
    assert kuramoto.snapshot()["active_observations"] == 0

    router.project_admitted_frame(two_ch)
    assert kuramoto.snapshot()["active_observations"] == 1
    router.reset()
    assert kuramoto.snapshot()["active_observations"] == 0


def test_costas_pll_sws_phase_compensation_and_ibi_parity() -> None:
    """Costas PLL DC-blocker compensation and IBI coasting match < 1e-13 across Rust and Python."""

    def _signed_diff(a: float, b: float) -> float:
        return math.atan2(math.sin(a - b), math.cos(a - b))

    bridges = [SensorProjectorBridge(prefer_rust=False)]
    preferred = SensorProjectorBridge()
    if preferred.has_rust:
        bridges.append(preferred)

    # 1. Slow-wave (0.85 Hz @ 50 Hz, 180 s with +100 uV DC offset) steady-state bias <= 0.5 deg
    fs = 50
    f0 = 0.85
    n_total = 180 * fs
    window = round(2.0 * fs / f0)
    warmup_n = n_total - window
    cfg_sws = ChannelProjectionConfig(mode="causal_quadrature_pll", center_hz=f0)
    sws_ch = [ChannelDescriptor(index=0, channel_id="fz", measure_id="eeg.sws", unit_ucum="uV")]

    final_phases: list[float] = []
    for bridge in bridges:
        bridge.configure_channel("eeg.sws", 0, cfg_sws)
        warmup_vals = [
            100.0 + 40.0 * math.cos(math.tau * f0 * n / fs + 0.7) for n in range(warmup_n)
        ]
        bridge.ingest_frame(
            _frame(stream_id="eeg.sws", seq=1, num_hz=fs, channels=sws_ch, values=warmup_vals)
        )
        sum_err = 0.0
        last_phase = 0.0
        for idx, n in enumerate(range(warmup_n, n_total), start=2):
            true_phase = math.tau * f0 * n / fs + 0.7
            val = 100.0 + 40.0 * math.cos(true_phase)
            out = bridge.ingest_frame(
                _frame(stream_id="eeg.sws", seq=idx, num_hz=fs, channels=sws_ch, values=[val])
            )
            last_phase = out["channels"][0]["phase_rad"]
            sum_err += _signed_diff(last_phase, true_phase)
        mean_bias_deg = math.degrees(sum_err / window)
        assert abs(mean_bias_deg) <= 0.5, f"SWS bias {mean_bias_deg:+.3f} deg exceeded 0.5 deg"
        final_phases.append(last_phase)

    if len(final_phases) == 2:
        assert abs(final_phases[0] - final_phases[1]) < 1.0e-13

    # 2. Event-driven IBI: rate_hz invariance, rejected interval coast, and fallback period
    ibi_ch = [ChannelDescriptor(index=0, channel_id="rr", measure_id="cardiac.rr", unit_ucum="ms")]
    cfg_ibi = ChannelProjectionConfig(mode="interval_beat_to_phase")
    ibi_outputs: list[tuple[float, float, float]] = []
    for bridge in bridges:
        bridge.reset()
        bridge.configure_channel("ibi.1hz", 0, cfg_ibi)
        bridge.configure_channel("ibi.10hz", 0, cfg_ibi)
        r1 = bridge.ingest_frame(
            _frame(
                stream_id="ibi.1hz",
                seq=1,
                num_hz=1,
                channels=ibi_ch,
                values=[800.0, 800.0, 800.0],
            )
        )
        r10 = bridge.ingest_frame(
            _frame(
                stream_id="ibi.10hz",
                seq=1,
                num_hz=10,
                channels=ibi_ch,
                values=[800.0, 800.0, 800.0],
            )
        )
        assert abs(_signed_diff(r1["channels"][0]["phase_rad"], 0.0)) < 1.0e-12
        assert abs(_signed_diff(r10["channels"][0]["phase_rad"], 0.0)) < 1.0e-12

        # Coast across 100 ms rejected artifact then 0.0 sentinel at 2 Hz (0.5 s fallback)
        r_coast1 = bridge.ingest_frame(
            _frame(stream_id="ibi.1hz", seq=2, num_hz=2, channels=ibi_ch, values=[100.0])
        )
        exp1 = math.tau * (100.0 / 800.0)
        assert abs(_signed_diff(r_coast1["channels"][0]["phase_rad"], exp1)) < 1.0e-12

        r_coast2 = bridge.ingest_frame(
            _frame(stream_id="ibi.1hz", seq=3, num_hz=2, channels=ibi_ch, values=[0.0])
        )
        exp2 = (exp1 + (math.tau / 0.8) * 0.5) % math.tau
        assert abs(_signed_diff(r_coast2["channels"][0]["phase_rad"], exp2)) < 1.0e-12

        r_resync = bridge.ingest_frame(
            _frame(stream_id="ibi.1hz", seq=4, num_hz=2, channels=ibi_ch, values=[800.0])
        )
        assert abs(_signed_diff(r_resync["channels"][0]["phase_rad"], 0.0)) < 1.0e-12
        ibi_outputs.append(
            (
                r_coast1["channels"][0]["phase_rad"],
                r_coast2["channels"][0]["phase_rad"],
                r_resync["channels"][0]["phase_rad"],
            )
        )

    if len(ibi_outputs) == 2:
        for a, b in zip(ibi_outputs[0], ibi_outputs[1], strict=True):
            assert abs(a - b) < 1.0e-13
