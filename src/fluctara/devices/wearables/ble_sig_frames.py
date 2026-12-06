# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bluetooth SIG Standard GATT Canonical SignalFrame Builders
"""Convert decoded Bluetooth SIG GATT measurements into ``fluctara.frame.v1`` frames.

Preserves explicit UCUM units, pseudonymous ``0x180A`` DIS provenance,
honest host-receive timing provenance, and separate quality annotations when
sensor status flags or out-of-band temperatures occur.
"""

from __future__ import annotations

from fluctara.contracts.frames import (
    ChannelDescriptor,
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
from fluctara.devices.wearables.ble_sig_profiles import (
    BleDeviceInformation,
    BlePlxMeasurement,
    BleSigProfileError,
    BleTemperatureMeasurement,
)

#: Canonical ``source_kind`` for Bluetooth SIG ``0x1822`` PLX pulse oximeters.
BLE_PLX_SOURCE_KIND = "wearable.ble.plx_0x1822"

#: Canonical ``source_kind`` for Bluetooth SIG ``0x1809`` Health Thermometers.
BLE_THERMOMETER_SOURCE_KIND = "wearable.ble.hts_0x1809"

#: Canonical ``source_kind`` for Bluetooth SIG ``0x180F`` Battery Level readings.
BLE_BATTERY_SOURCE_KIND = "wearable.ble.bas_0x180f"

#: Default one-sigma timing uncertainty in nanoseconds for standard BLE GATT notifications.
BLE_SIG_DEFAULT_UNCERTAINTY_NS = 10_000_000

_PHYSIO_TEMP_MIN_CEL = 30.0
_PHYSIO_TEMP_MAX_CEL = 45.0


def _validate_non_negative_int(value: int, name: str) -> int:
    """Reject booleans and negative integers for frame timing and sequencing."""
    if isinstance(value, bool) or value < 0:
        raise BleSigProfileError(f"{name} must be a non-negative integer")
    return value


def _build_host_time_point(
    *,
    source_id: str,
    epoch_id: str,
    sequence: int,
    host_ticks_ns: int,
    uncertainty_ns: int,
) -> TimePoint:
    """Build a canonical host-receive ``TimePoint`` for BLE GATT notifications."""
    seq = _validate_non_negative_int(sequence, "sequence")
    ticks = _validate_non_negative_int(host_ticks_ns, "host_ticks_ns")
    unc = _validate_non_negative_int(uncertainty_ns, "uncertainty_ns")
    return TimePoint(
        schema="fluctara.scientific-time.v1",
        role=TimeRole.HOST_RECEIVE,
        origin=TimeOrigin.HOST_OBSERVED,
        domain_id=f"host:{source_id}",
        epoch_id=epoch_id,
        ticks=ticks,
        sequence=seq,
        uncertainty_ns=unc,
    )


def _build_source(
    *,
    source_id: str,
    source_kind: str,
    device_info: BleDeviceInformation | None,
) -> SourceIdentity:
    """Build a canonical ``SourceIdentity`` enriched with sanitised ``0x180A`` DIS fields."""
    if device_info is None:
        return SourceIdentity(
            source_id=source_id,
            source_kind=source_kind,
            simulated=False,
        )
    return SourceIdentity(
        source_id=source_id,
        source_kind=source_kind,
        manufacturer=device_info.manufacturer,
        model=device_info.model,
        firmware=device_info.firmware,
        hardware_id_hash=device_info.hardware_id_hash,
        simulated=False,
    )


def ble_plx_to_signal_frame(
    measurement: BlePlxMeasurement,
    *,
    stream_id: str,
    source_id: str,
    epoch_id: str,
    sequence: int,
    host_ticks_ns: int,
    device_info: BleDeviceInformation | None = None,
    uncertainty_ns: int = BLE_SIG_DEFAULT_UNCERTAINTY_NS,
) -> SignalFrame:
    """Convert a ``BlePlxMeasurement`` into a canonical ``fluctara.frame.v1`` frame.

    Emits ``oximetry.spo2`` (``%``), ``cardiac.hr`` (``{beats}/min``), and when
    present ``oximetry.pai`` (``%``). Non-zero ``device_and_sensor_status`` bits
    and unset spot-check clocks are surfaced as explicit quality annotations.
    """
    channels = [
        ChannelDescriptor(
            index=0,
            channel_id="spo2",
            measure_id="oximetry.spo2",
            unit_ucum="%",
        ),
        ChannelDescriptor(
            index=1,
            channel_id="pulse_rate",
            measure_id="cardiac.hr",
            unit_ucum="{beats}/min",
        ),
    ]
    values: list[int | float] = [measurement.spo2_pct, measurement.pulse_rate_bpm]
    if measurement.pulse_amplitude_index_pct is not None:
        channels.append(
            ChannelDescriptor(
                index=2,
                channel_id="pai",
                measure_id="oximetry.pai",
                unit_ucum="%",
            )
        )
        values.append(measurement.pulse_amplitude_index_pct)

    quality: list[QualityAnnotation] = []
    if measurement.device_and_sensor_status:
        quality.append(
            QualityAnnotation(
                code="ble.plx_sensor_status_flag",
                severity=QualitySeverity.WARNING,
                detail=f"status=0x{measurement.device_and_sensor_status:06x}",
            )
        )
    if measurement.device_clock_not_set:
        quality.append(
            QualityAnnotation(
                code="ble.plx_device_clock_unset",
                severity=QualitySeverity.INFORMATION,
            )
        )
    return SignalFrame(
        schema="fluctara.frame.v1",
        frame_type="signal",
        frame_id=f"{stream_id}:{sequence}",
        stream_id=stream_id,
        source=_build_source(
            source_id=source_id,
            source_kind=BLE_PLX_SOURCE_KIND,
            device_info=device_info,
        ),
        time=_build_host_time_point(
            source_id=source_id,
            epoch_id=epoch_id,
            sequence=sequence,
            host_ticks_ns=host_ticks_ns,
            uncertainty_ns=uncertainty_ns,
        ),
        privacy_class=PrivacyClass.HEALTH,
        authorization_refs=[],
        quality=quality,
        calibration_refs=[],
        transformation_refs=[],
        sampling_rate=SamplingRate(numerator_hz=1, denominator=1),
        sample_count=1,
        layout=SampleLayout.CHANNEL_MAJOR,
        channels=channels,
        samples=SamplePayload(encoding="float64", values=values),
        missing=[],
    )


def ble_temperature_to_signal_frame(
    measurement: BleTemperatureMeasurement,
    *,
    stream_id: str,
    source_id: str,
    epoch_id: str,
    sequence: int,
    host_ticks_ns: int,
    device_info: BleDeviceInformation | None = None,
    uncertainty_ns: int = BLE_SIG_DEFAULT_UNCERTAINTY_NS,
) -> SignalFrame:
    """Convert a ``BleTemperatureMeasurement`` into a canonical ``fluctara.frame.v1`` frame.

    Emits ``thermal.body_temp`` in ``Cel`` and attaches a warning quality
    annotation when the reading falls outside ``[30.0, 45.0] Cel``.
    """
    quality: list[QualityAnnotation] = []
    if not (_PHYSIO_TEMP_MIN_CEL <= measurement.celsius <= _PHYSIO_TEMP_MAX_CEL):
        quality.append(
            QualityAnnotation(
                code="ble.temp_out_of_physiological_band",
                severity=QualitySeverity.WARNING,
                channel_index=0,
                detail=f"celsius={measurement.celsius:.2f}",
            )
        )
    return SignalFrame(
        schema="fluctara.frame.v1",
        frame_type="signal",
        frame_id=f"{stream_id}:{sequence}",
        stream_id=stream_id,
        source=_build_source(
            source_id=source_id,
            source_kind=BLE_THERMOMETER_SOURCE_KIND,
            device_info=device_info,
        ),
        time=_build_host_time_point(
            source_id=source_id,
            epoch_id=epoch_id,
            sequence=sequence,
            host_ticks_ns=host_ticks_ns,
            uncertainty_ns=uncertainty_ns,
        ),
        privacy_class=PrivacyClass.HEALTH,
        authorization_refs=[],
        quality=quality,
        calibration_refs=[],
        transformation_refs=[],
        sampling_rate=SamplingRate(numerator_hz=1, denominator=1),
        sample_count=1,
        layout=SampleLayout.CHANNEL_MAJOR,
        channels=[
            ChannelDescriptor(
                index=0,
                channel_id="body_temp",
                measure_id="thermal.body_temp",
                unit_ucum="Cel",
            )
        ],
        samples=SamplePayload(encoding="float64", values=[measurement.celsius]),
        missing=[],
    )


def ble_battery_to_signal_frame(
    level_pct: int,
    *,
    stream_id: str,
    source_id: str,
    epoch_id: str,
    sequence: int,
    host_ticks_ns: int,
    device_info: BleDeviceInformation | None = None,
    uncertainty_ns: int = BLE_SIG_DEFAULT_UNCERTAINTY_NS,
) -> SignalFrame:
    """Convert a validated Bluetooth SIG ``0x2A19`` battery percentage into a SignalFrame."""
    if isinstance(level_pct, bool) or not (0 <= level_pct <= 100):
        raise BleSigProfileError(f"Battery level must be an integer in 0..100 %, got {level_pct}")
    quality: list[QualityAnnotation] = []
    if level_pct <= 15:
        quality.append(
            QualityAnnotation(
                code="ble.battery_low",
                severity=QualitySeverity.WARNING,
                channel_index=0,
                detail=f"level_pct={level_pct}",
            )
        )
    return SignalFrame(
        schema="fluctara.frame.v1",
        frame_type="signal",
        frame_id=f"{stream_id}:{sequence}",
        stream_id=stream_id,
        source=_build_source(
            source_id=source_id,
            source_kind=BLE_BATTERY_SOURCE_KIND,
            device_info=device_info,
        ),
        time=_build_host_time_point(
            source_id=source_id,
            epoch_id=epoch_id,
            sequence=sequence,
            host_ticks_ns=host_ticks_ns,
            uncertainty_ns=uncertainty_ns,
        ),
        privacy_class=PrivacyClass.HEALTH,
        authorization_refs=[],
        quality=quality,
        calibration_refs=[],
        transformation_refs=[],
        sampling_rate=SamplingRate(numerator_hz=1, denominator=1),
        sample_count=1,
        layout=SampleLayout.CHANNEL_MAJOR,
        channels=[
            ChannelDescriptor(
                index=0,
                channel_id="battery",
                measure_id="device.battery_level",
                unit_ucum="%",
            )
        ],
        samples=SamplePayload(encoding="float64", values=[float(level_pct)]),
        missing=[],
    )


__all__ = [
    "BLE_BATTERY_SOURCE_KIND",
    "BLE_PLX_SOURCE_KIND",
    "BLE_SIG_DEFAULT_UNCERTAINTY_NS",
    "BLE_THERMOMETER_SOURCE_KIND",
    "ble_battery_to_signal_frame",
    "ble_plx_to_signal_frame",
    "ble_temperature_to_signal_frame",
]
