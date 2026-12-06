# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Movesense GSP Canonical SignalFrame Builders
"""Convert decoded Movesense GSP batches into canonical ``fluctara.frame.v1`` frames.

Every builder preserves explicit UCUM units, monotonic frame sequence metadata,
and honest timing provenance (``host_receive`` / ``host_observed`` when host
timestamps are supplied, or ``source_device`` / ``device_measured`` when only
the relative device millisecond counter is carried).
"""

from __future__ import annotations

from fluctara.contracts.frames import (
    ChannelDescriptor,
    PrivacyClass,
    QualityAnnotation,
    SampleLayout,
    SamplePayload,
    SamplingRate,
    SignalFrame,
    SourceIdentity,
    TimeOrigin,
    TimePoint,
    TimeRole,
)
from fluctara.devices.wearables.movesense_gsp import (
    MovesenseEcgBatch,
    MovesenseHrSample,
    MovesenseImu9Batch,
    MovesenseProtocolError,
    MovesenseTempSample,
)

#: Canonical ``source_kind`` string emitted for Movesense GSP frames.
MOVESENSE_SOURCE_KIND = "wearable.ble.movesense_gsp"

#: Default one-sigma timing uncertainty in nanoseconds for BLE GATT notifications.
MOVESENSE_DEFAULT_UNCERTAINTY_NS = 8_000_000

_IMU9_CHANNEL_SPECS: tuple[tuple[str, str, str], ...] = (
    ("acc_x", "motion.acc_x", "m/s2"),
    ("acc_y", "motion.acc_y", "m/s2"),
    ("acc_z", "motion.acc_z", "m/s2"),
    ("gyro_x", "motion.gyro_x", "deg/s"),
    ("gyro_y", "motion.gyro_y", "deg/s"),
    ("gyro_z", "motion.gyro_z", "deg/s"),
    ("mag_x", "motion.mag_x", "uT"),
    ("mag_y", "motion.mag_y", "uT"),
    ("mag_z", "motion.mag_z", "uT"),
)


def _validate_non_negative_int(value: int, name: str) -> int:
    """Reject booleans and negative integers for frame timing and sequencing."""
    if isinstance(value, bool) or value < 0:
        raise MovesenseProtocolError(f"{name} must be a non-negative integer")
    return value


def _build_time_point(
    *,
    source_id: str,
    epoch_id: str,
    sequence: int,
    host_ticks_ns: int | None,
    device_timestamp_ms: int | None,
    uncertainty_ns: int,
) -> TimePoint:
    """Build a canonical ``TimePoint`` from host ticks or relative sensor clock."""
    seq = _validate_non_negative_int(sequence, "sequence")
    unc = _validate_non_negative_int(uncertainty_ns, "uncertainty_ns")
    if host_ticks_ns is not None:
        ticks = _validate_non_negative_int(host_ticks_ns, "host_ticks_ns")
        role = TimeRole.HOST_RECEIVE
        origin = TimeOrigin.HOST_OBSERVED
        domain_id = f"host:{source_id}"
    elif device_timestamp_ms is not None:
        ticks = _validate_non_negative_int(device_timestamp_ms, "device_timestamp_ms") * 1_000_000
        role = TimeRole.SOURCE_DEVICE
        origin = TimeOrigin.DEVICE_MEASURED
        domain_id = f"device:{source_id}"
    else:
        raise MovesenseProtocolError("either host_ticks_ns or device_timestamp_ms must be provided")
    return TimePoint(
        schema="fluctara.scientific-time.v1",
        role=role,
        origin=origin,
        domain_id=domain_id,
        epoch_id=epoch_id,
        ticks=ticks,
        sequence=seq,
        uncertainty_ns=unc,
    )


def _build_source_identity(
    *,
    source_id: str,
    model: str,
) -> SourceIdentity:
    """Create canonical Movesense provenance metadata."""
    return SourceIdentity(
        source_id=source_id,
        source_kind=MOVESENSE_SOURCE_KIND,
        manufacturer="Movesense",
        model=model,
        simulated=False,
    )


def movesense_ecg_to_signal_frame(
    batch: MovesenseEcgBatch,
    *,
    stream_id: str,
    source_id: str,
    epoch_id: str,
    sequence: int,
    host_ticks_ns: int | None = None,
    model: str = "Movesense HR2",
    uncertainty_ns: int = MOVESENSE_DEFAULT_UNCERTAINTY_NS,
    quality: list[QualityAnnotation] | None = None,
) -> SignalFrame:
    """Convert a ``MovesenseEcgBatch`` into a canonical ``fluctara.frame.v1`` frame.

    Emits one channel (``cardiac.ecg`` in ``uV``) at ``batch.sample_rate_hz``.
    """
    time_point = _build_time_point(
        source_id=source_id,
        epoch_id=epoch_id,
        sequence=sequence,
        host_ticks_ns=host_ticks_ns,
        device_timestamp_ms=batch.timestamp_ms,
        uncertainty_ns=uncertainty_ns,
    )
    return SignalFrame(
        schema="fluctara.frame.v1",
        frame_type="signal",
        frame_id=f"{stream_id}:{sequence}",
        stream_id=stream_id,
        source=_build_source_identity(source_id=source_id, model=model),
        time=time_point,
        privacy_class=PrivacyClass.HEALTH,
        authorization_refs=[],
        quality=list(quality) if quality is not None else [],
        calibration_refs=[],
        transformation_refs=[],
        sampling_rate=SamplingRate(numerator_hz=batch.sample_rate_hz, denominator=1),
        sample_count=len(batch.samples_uv),
        layout=SampleLayout.CHANNEL_MAJOR,
        channels=[
            ChannelDescriptor(
                index=0,
                channel_id="ecg",
                measure_id="cardiac.ecg",
                unit_ucum="uV",
            )
        ],
        samples=SamplePayload(encoding="float64", values=list(batch.samples_uv)),
        missing=[],
    )


def movesense_hr_to_signal_frame(
    sample: MovesenseHrSample,
    *,
    stream_id: str,
    source_id: str,
    epoch_id: str,
    sequence: int,
    host_ticks_ns: int,
    model: str = "Movesense HR2",
    uncertainty_ns: int = MOVESENSE_DEFAULT_UNCERTAINTY_NS,
    quality: list[QualityAnnotation] | None = None,
) -> SignalFrame:
    """Convert a ``MovesenseHrSample`` into a canonical ``fluctara.frame.v1`` frame.

    When beat-to-beat ``rr_ms`` intervals are present, emits ``cardiac.rr`` in
    ``ms`` so the causal sensor projector automatically selects
    ``interval_beat_to_phase``; otherwise emits ``cardiac.hr`` in
    ``{beats}/min``.
    """
    time_point = _build_time_point(
        source_id=source_id,
        epoch_id=epoch_id,
        sequence=sequence,
        host_ticks_ns=host_ticks_ns,
        device_timestamp_ms=None,
        uncertainty_ns=uncertainty_ns,
    )
    if sample.rr_ms:
        descriptor = ChannelDescriptor(
            index=0,
            channel_id="rr0",
            measure_id="cardiac.rr",
            unit_ucum="ms",
        )
        values: list[int | float] = [float(rr) for rr in sample.rr_ms]
    else:
        descriptor = ChannelDescriptor(
            index=0,
            channel_id="hr0",
            measure_id="cardiac.hr",
            unit_ucum="{beats}/min",
        )
        values = [sample.average_bpm]
    return SignalFrame(
        schema="fluctara.frame.v1",
        frame_type="signal",
        frame_id=f"{stream_id}:{sequence}",
        stream_id=stream_id,
        source=_build_source_identity(source_id=source_id, model=model),
        time=time_point,
        privacy_class=PrivacyClass.HEALTH,
        authorization_refs=[],
        quality=list(quality) if quality is not None else [],
        calibration_refs=[],
        transformation_refs=[],
        sampling_rate=SamplingRate(numerator_hz=1, denominator=1),
        sample_count=len(values),
        layout=SampleLayout.CHANNEL_MAJOR,
        channels=[descriptor],
        samples=SamplePayload(encoding="float64", values=values),
        missing=[],
    )


def movesense_imu9_to_signal_frame(
    batch: MovesenseImu9Batch,
    *,
    stream_id: str,
    source_id: str,
    epoch_id: str,
    sequence: int,
    host_ticks_ns: int | None = None,
    model: str = "Movesense HR2",
    uncertainty_ns: int = MOVESENSE_DEFAULT_UNCERTAINTY_NS,
    quality: list[QualityAnnotation] | None = None,
) -> SignalFrame:
    """Convert a ``MovesenseImu9Batch`` into a 9-channel ``fluctara.frame.v1`` frame.

    Channel order in channel-major layout:
    ``acc_x/y/z`` (``m/s2``), ``gyro_x/y/z`` (``deg/s``), ``mag_x/y/z`` (``uT``).
    """
    time_point = _build_time_point(
        source_id=source_id,
        epoch_id=epoch_id,
        sequence=sequence,
        host_ticks_ns=host_ticks_ns,
        device_timestamp_ms=batch.timestamp_ms,
        uncertainty_ns=uncertainty_ns,
    )
    channels = [
        ChannelDescriptor(
            index=idx,
            channel_id=channel_id,
            measure_id=measure_id,
            unit_ucum=unit_ucum,
        )
        for idx, (channel_id, measure_id, unit_ucum) in enumerate(_IMU9_CHANNEL_SPECS)
    ]
    values: list[int | float] = [
        *(vec[0] for vec in batch.acc_m_s2),
        *(vec[1] for vec in batch.acc_m_s2),
        *(vec[2] for vec in batch.acc_m_s2),
        *(vec[0] for vec in batch.gyro_deg_s),
        *(vec[1] for vec in batch.gyro_deg_s),
        *(vec[2] for vec in batch.gyro_deg_s),
        *(vec[0] for vec in batch.mag_ut),
        *(vec[1] for vec in batch.mag_ut),
        *(vec[2] for vec in batch.mag_ut),
    ]
    return SignalFrame(
        schema="fluctara.frame.v1",
        frame_type="signal",
        frame_id=f"{stream_id}:{sequence}",
        stream_id=stream_id,
        source=_build_source_identity(source_id=source_id, model=model),
        time=time_point,
        privacy_class=PrivacyClass.HEALTH,
        authorization_refs=[],
        quality=list(quality) if quality is not None else [],
        calibration_refs=[],
        transformation_refs=[],
        sampling_rate=SamplingRate(numerator_hz=batch.sample_rate_hz, denominator=1),
        sample_count=len(batch.acc_m_s2),
        layout=SampleLayout.CHANNEL_MAJOR,
        channels=channels,
        samples=SamplePayload(encoding="float64", values=values),
        missing=[],
    )


def movesense_temp_to_signal_frame(
    sample: MovesenseTempSample,
    *,
    stream_id: str,
    source_id: str,
    epoch_id: str,
    sequence: int,
    host_ticks_ns: int | None = None,
    model: str = "Movesense HR2",
    uncertainty_ns: int = MOVESENSE_DEFAULT_UNCERTAINTY_NS,
    quality: list[QualityAnnotation] | None = None,
) -> SignalFrame:
    """Convert a ``MovesenseTempSample`` into a canonical ``fluctara.frame.v1`` frame.

    Emits one channel (``thermal.skin_temp`` in ``Cel``) at ``1 Hz``.
    """
    time_point = _build_time_point(
        source_id=source_id,
        epoch_id=epoch_id,
        sequence=sequence,
        host_ticks_ns=host_ticks_ns,
        device_timestamp_ms=sample.timestamp_ms,
        uncertainty_ns=uncertainty_ns,
    )
    return SignalFrame(
        schema="fluctara.frame.v1",
        frame_type="signal",
        frame_id=f"{stream_id}:{sequence}",
        stream_id=stream_id,
        source=_build_source_identity(source_id=source_id, model=model),
        time=time_point,
        privacy_class=PrivacyClass.HEALTH,
        authorization_refs=[],
        quality=list(quality) if quality is not None else [],
        calibration_refs=[],
        transformation_refs=[],
        sampling_rate=SamplingRate(numerator_hz=1, denominator=1),
        sample_count=1,
        layout=SampleLayout.CHANNEL_MAJOR,
        channels=[
            ChannelDescriptor(
                index=0,
                channel_id="skin_temp",
                measure_id="thermal.skin_temp",
                unit_ucum="Cel",
            )
        ],
        samples=SamplePayload(encoding="float64", values=[sample.celsius]),
        missing=[],
    )


__all__ = [
    "MOVESENSE_DEFAULT_UNCERTAINTY_NS",
    "MOVESENSE_SOURCE_KIND",
    "movesense_ecg_to_signal_frame",
    "movesense_hr_to_signal_frame",
    "movesense_imu9_to_signal_frame",
    "movesense_temp_to_signal_frame",
]
