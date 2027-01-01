# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Canonical Device Frames
"""Construct canonical signal frames at device and replay boundaries.

Adapters use :class:`SignalFrameFactory` instead of emitting ambiguous
``timestamp`` dictionaries. The compatibility projection remains available for
older in-process consumers, but it retains the canonical frame alongside the
legacy channel-major values and never promotes an unknown source clock.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from itertools import chain
from typing import Any

from fluctara.contracts.frames import (
    AuthorizationReference,
    BodySite,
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

#: ``BodySite.placement`` of an electrode whose site the device's hardware fixes (headset or cap).
FIXED_MONTAGE_PLACEMENT = "device_fixed_montage"


@dataclass(frozen=True)
class SignalChannel:
    """Open channel metadata supplied by a device adapter."""

    channel_id: str
    measure_id: str
    unit_ucum: str
    #: Electrode site (a 10-10 label such as ``"TP9"``) when the hardware fixes it, else ``None``.
    body_site: str | None = None


class SignalFrameFactory:
    """Build bounded channel-major :class:`SignalFrame` values.

    ``simulated=True`` is reserved for deterministic replay or generated data
    and therefore uses a simulation clock. Live adapters use host-monotonic
    receipt time unless they hold separate evidence for a device clock.
    """

    def __init__(
        self,
        *,
        stream_id: str,
        source_id: str,
        source_kind: str,
        channels: Sequence[SignalChannel],
        sample_rate_hz: int | float,
        epoch_id: str,
        simulated: bool,
        manufacturer: str | None = None,
        model: str | None = None,
        firmware: str | None = None,
        hardware_id_hash: str | None = None,
        privacy_class: PrivacyClass = PrivacyClass.HEALTH,
        authorization_refs: Sequence[AuthorizationReference] = (),
        uncertainty_ns: int = 1_000_000,
    ) -> None:
        """Describe the stream's source and channels once; ``ValueError`` without a channel."""
        if not channels:
            raise ValueError("signal frame factory requires at least one channel")
        self._stream_id = stream_id
        self._source = SourceIdentity(
            source_id=source_id,
            source_kind=source_kind,
            manufacturer=manufacturer,
            model=model,
            firmware=firmware,
            hardware_id_hash=hardware_id_hash,
            simulated=simulated,
        )
        self._channels = [
            ChannelDescriptor(
                index=index,
                channel_id=channel.channel_id,
                measure_id=channel.measure_id,
                unit_ucum=channel.unit_ucum,
                axes=[],
                body_site=(
                    None
                    if channel.body_site is None
                    else BodySite(site_id=channel.body_site, placement=FIXED_MONTAGE_PLACEMENT)
                ),
            )
            for index, channel in enumerate(channels)
        ]
        self._sampling_rate = exact_sampling_rate(sample_rate_hz)
        self._epoch_id = epoch_id
        self._simulated = simulated
        self._privacy_class = privacy_class
        self._authorization_refs = list(authorization_refs)
        self._uncertainty_ns = uncertainty_ns

    def build(
        self,
        channel_major: Sequence[Sequence[int | float]],
        *,
        ticks: int,
        sequence: int,
        missing: Sequence[MissingSpan] = (),
        quality: Sequence[QualityAnnotation] = (),
        extensions: Mapping[str, Any] | None = None,
        time_role: TimeRole | None = None,
        time_origin: TimeOrigin | None = None,
        uncertainty_ns: int | None = None,
    ) -> SignalFrame:
        """Build one canonical frame from equal-length channel vectors.

        Parameters
        ----------
        channel_major : Sequence[Sequence[int | float]]
            Channel-major numeric sample vectors matching the factory's channel descriptors.
        ticks : int
            Timestamp ticks in nanoseconds on the stream's declared clock domain.
        sequence : int
            Monotonic frame sequence counter for this stream session.
        missing : Sequence[MissingSpan]
            Optional explicit missing-sample intervals.
        quality : Sequence[QualityAnnotation]
            Optional machine-readable quality annotations.
        extensions : Mapping[str, Any] | None
            Optional bounded forward-compatible v1 extension fields (such as hardware
            ``source_timestamp_ns`` and ``clock_drift_ns``).
        time_role : TimeRole | None
            Optional explicit :class:`TimeRole` override for non-simulated frames
            (for example :attr:`TimeRole.EXPERIMENT_CORRECTED` after LSL clock sync).
        time_origin : TimeOrigin | None
            Optional explicit :class:`TimeOrigin` paired with ``time_role``.
        uncertainty_ns : int | None
            Optional per-frame timing uncertainty override in nanoseconds.

        Returns
        -------
        SignalFrame
            Canonical frame assembled from the acquired samples.

        Raises
        ------
        ValueError
            The channel payloads do not match the frame descriptors.
        """
        if len(channel_major) != len(self._channels):
            raise ValueError("channel payload count does not match channel descriptors")
        lengths = {len(values) for values in channel_major}
        if len(lengths) != 1 or not lengths or next(iter(lengths)) == 0:
            raise ValueError("channel payloads must be non-empty and equal length")
        sample_count = lengths.pop()
        if self._simulated:
            role = TimeRole.SYNTHETIC_SIMULATION
            origin = TimeOrigin.SYNTHETIC
            domain_id = f"simulation:{self._stream_id}"
        else:
            role = time_role if time_role is not None else TimeRole.HOST_RECEIVE
            origin = time_origin if time_origin is not None else TimeOrigin.HOST_OBSERVED
            domain_id = "host.monotonic"
        frame_uncertainty_ns = (
            uncertainty_ns if uncertainty_ns is not None else self._uncertainty_ns
        )
        payload: dict[str, Any] = {
            "schema": "fluctara.frame.v1",
            "frame_type": "signal",
            "frame_id": f"{self._stream_id}:{sequence}",
            "stream_id": self._stream_id,
            "source": self._source,
            "time": TimePoint(
                schema="fluctara.scientific-time.v1",
                role=role,
                origin=origin,
                domain_id=domain_id,
                epoch_id=self._epoch_id,
                ticks=ticks,
                sequence=sequence,
                uncertainty_ns=frame_uncertainty_ns,
            ),
            "privacy_class": self._privacy_class,
            "authorization_refs": self._authorization_refs,
            "quality": list(quality),
            "calibration_refs": [],
            "transformation_refs": [],
            "sampling_rate": self._sampling_rate,
            "sample_count": sample_count,
            "layout": SampleLayout.CHANNEL_MAJOR,
            "channels": self._channels,
            "samples": SamplePayload(
                encoding="float64",
                values=list(chain.from_iterable(channel_major)),
            ),
            "missing": list(missing),
        }
        if extensions:
            payload.update(extensions)
        return SignalFrame.model_validate(payload)


def exact_sampling_rate(sample_rate_hz: int | float) -> SamplingRate:
    """Return an exact bounded rational representation of a finite rate."""
    rate = Fraction(str(sample_rate_hz)).limit_denominator(1_000_000)
    if rate <= 0:
        raise ValueError("sample rate must be positive")
    return SamplingRate(numerator_hz=rate.numerator, denominator=rate.denominator)


def signal_frame_channels(frame: SignalFrame) -> list[list[int | float]]:
    """Project a canonical signal payload to channel-major vectors."""
    channel_count = len(frame.channels)
    sample_count = frame.sample_count
    values = frame.samples.values
    if frame.layout is SampleLayout.CHANNEL_MAJOR:
        return [
            list(values[index * sample_count : (index + 1) * sample_count])
            for index in range(channel_count)
        ]
    return [list(values[index::channel_count]) for index in range(channel_count)]


def invalid_channels(frame: SignalFrame) -> frozenset[int]:
    """Return the indices of the channels whose samples the producer marks as invalid.

    A mark without a channel, or with an index that no channel has, covers the whole frame.
    """
    every = frozenset(channel.index for channel in frame.channels)
    marked = {
        item.channel_index for item in frame.quality if item.severity is QualitySeverity.INVALID
    }
    return frozenset(index for index in every if index in marked) if marked <= every else every


def loop_channels(frame: SignalFrame, *, scored: bool) -> frozenset[int]:
    """Return the indices of the channels that a running loop reads one by one.

    Every beat interval feeds the heart-rate variability of the session. The entrainment
    scorer reads the first EEG channel of a frame, when one is attached (``scored``).
    """
    beats = {c.index for c in frame.channels if _is_ibi_channel(c.measure_id, c.unit_ucum)}
    return frozenset(beats.union(_eeg_indices(frame)[:1] if scored else ()))


def is_projected_eeg(measure_id: str, unit_ucum: str) -> bool:
    """Tell whether :func:`signal_frame_to_device_data` lists such a channel as EEG."""
    return (
        measure_id.lower() not in _NON_EEG_EXG_KEYS
        and not _is_ibi_channel(measure_id, unit_ucum)
        and _is_eeg_channel(measure_id, unit_ucum)
    )


def _eeg_indices(frame: SignalFrame) -> list[int]:
    """Return the indices of the channels that are projected as EEG, in their order."""
    return [c.index for c in frame.channels if is_projected_eeg(c.measure_id, c.unit_ucum)]


def _invalid_eeg_places(frame: SignalFrame) -> dict[str, list[int]]:
    """Name the places of invalid channels among the projected EEG, or return nothing."""
    invalid = invalid_channels(frame)
    places = [place for place, index in enumerate(_eeg_indices(frame)) if index in invalid]
    return {"invalid_eeg_channels": places} if places else {}


def _is_ibi_channel(measure_id: str, unit_ucum: str) -> bool:
    """Recognise interbeat interval measures expressed in seconds or milliseconds."""
    m = measure_id.lower()
    u = unit_ucum.lower()
    return any(tok in m for tok in ("rr", "ibi", "interbeat")) and u in {"ms", "s"}


#: Projected keys of the ExG rows that are not EEG. They carry microvolt potentials too, so they
#: are matched before :func:`_is_eeg_channel`, which reads any potential or microvolt channel as
#: EEG; otherwise EMG, ECG and EOG rows would feed EEG band powers.
_NON_EEG_EXG_KEYS: dict[str, str] = {
    "exg.auxiliary": "exg_aux_channels",
    "emg.potential": "emg_channels",
    "ecg.potential": "ecg_channels",
    "eog.potential": "eog_channels",
}


def _is_eeg_channel(measure_id: str, unit_ucum: str) -> bool:
    """Identify EEG channels from the measure name or a microvolt unit."""
    m = measure_id.lower()
    u = unit_ucum.lower()
    return "eeg" in m or "potential" in m or u in {"uv", "µv"}


_EXACT_AUXILIARY_KEYS = {
    "electrodermal.voltage": "eda_voltage_channels",
    "optical.count": "optical_channels",
    "device.temperature": "device_temperature_channels",
    "ambient.illuminance": "light_channels",
    "imu.magnetic_flux_density": "magnetometer_channels",
}


def _auxiliary_modality_key(measure_id: str) -> str | None:
    """Map an auxiliary canonical measure identifier to its projected payload key."""
    m = measure_id.lower()
    if m in _EXACT_AUXILIARY_KEYS:
        return _EXACT_AUXILIARY_KEYS[m]
    # Before the EDA test: "impedance" contains "eda".
    if "impedance" in m:
        return "impedance_channels"
    if "ppg" in m:
        return "ppg_channels"
    if "eda" in m or "conductance" in m:
        return "eda_channels"
    if "temperature" in m:
        return "temperature_channels"
    if "acceleration" in m or "accel" in m:
        return "accel_channels"
    if "angular_velocity" in m or "gyro" in m:
        return "gyro_channels"
    if "marker" in m:
        return "marker_channels"
    if "battery" in m:
        return "battery_channels"
    return None


_MOTION_CONVERSIONS: dict[tuple[str, str], Callable[[float], float]] = {
    ("accel_channels", "m[g]"): lambda v: v / 1000,
    ("gyro_channels", "10*-3.deg/s"): lambda v: v / 1000,
    ("accel_channels", "m/s2"): lambda v: v / 9.80665,
    ("gyro_channels", "rad/s"): math.degrees,
    ("magnetometer_channels", "uT"): lambda v: v * 10,
}


def _auxiliary_values(key: str, unit: str, values: list[int | float]) -> list[int | float]:
    """Project g, degrees/s and milligauss without changing native samples."""
    if convert := _MOTION_CONVERSIONS.get((key, unit)):
        return [convert(v) for v in values]
    return values


def _projectable_channels(
    frame: SignalFrame,
) -> Iterator[tuple[ChannelDescriptor, list[int | float]]]:
    """Exclude unavailable motion blocks from the view without shortening their timeline.

    A channel that the producer marks as invalid stays in the view without its values.
    """
    invalid = invalid_channels(frame)
    unavailable = {q.channel_index for q in frame.quality if q.code == "not_reported"}
    channels = signal_frame_channels(frame)
    for index, (desc, values) in enumerate(zip(frame.channels, channels, strict=True)):
        if index in unavailable and desc.measure_id.startswith("imu."):
            continue
        yield desc, [] if desc.index in invalid else values


def signal_frame_to_device_data(frame: SignalFrame) -> dict[str, Any]:
    """Project a canonical frame for modality-aware coordinator and HTTP consumers.

    A channel that the producer marks as invalid keeps its place but gives no values, and its
    beat intervals are left out. ``invalid_eeg_channels`` names the places of such EEG channels
    when there are any. The values as sent stay in ``frame``.
    """
    rate = frame.sampling_rate.numerator_hz / frame.sampling_rate.denominator
    eeg_channels: list[list[int | float]] = []
    rr_intervals_ms: list[float] = []
    auxiliary: dict[str, list[list[int | float]]] = {}
    for descriptor, values in _projectable_channels(frame):
        if _is_ibi_channel(descriptor.measure_id, descriptor.unit_ucum):
            scale = 1000.0 if descriptor.unit_ucum.lower() == "s" else 1.0
            for raw in values:
                ibi_ms = float(raw) * scale
                if 200.0 <= ibi_ms <= 3000.0:
                    rr_intervals_ms.append(ibi_ms)
        elif (exg_key := _NON_EEG_EXG_KEYS.get(descriptor.measure_id.lower())) is not None:
            auxiliary.setdefault(exg_key, []).append(values)
        elif _is_eeg_channel(descriptor.measure_id, descriptor.unit_ucum):
            eeg_channels.append(values)
        else:
            aux_key = _auxiliary_modality_key(descriptor.measure_id)
            if aux_key is not None:
                auxiliary.setdefault(aux_key, []).append(
                    _auxiliary_values(aux_key, descriptor.unit_ucum, values)
                )

    projected: dict[str, Any] = {
        "frame": frame.model_dump(mode="json", by_alias=True),
        "eeg_channels": eeg_channels,
        "sample_rate": rate,
        "timestamp": frame.time.ticks / 1_000_000_000,
    }
    if rr_intervals_ms:
        projected["hr_rr_ms"] = rr_intervals_ms[-1]
        projected["rr_intervals_ms"] = rr_intervals_ms
    projected.update(auxiliary, **_invalid_eeg_places(frame))
    if frame.source_timestamp_ns is not None:
        projected["source_timestamp_ns"] = frame.source_timestamp_ns
    if frame.clock_drift_ns is not None:
        projected["clock_drift_ns"] = frame.clock_drift_ns
    return projected


__all__ = [
    "SignalChannel",
    "SignalFrameFactory",
    "exact_sampling_rate",
    "invalid_channels",
    "is_projected_eeg",
    "loop_channels",
    "signal_frame_channels",
    "signal_frame_to_device_data",
]
