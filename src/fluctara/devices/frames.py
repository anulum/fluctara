# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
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

from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
from itertools import chain
from typing import Any

from fluctara.contracts.frames import (
    AuthorizationReference,
    ChannelDescriptor,
    MissingSpan,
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


@dataclass(frozen=True)
class SignalChannel:
    """Open channel metadata supplied by a device adapter."""

    channel_id: str
    measure_id: str
    unit_ucum: str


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
                body_site=None,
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
    ) -> SignalFrame:
        """Build one canonical frame from equal-length channel vectors."""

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
            role = TimeRole.HOST_RECEIVE
            origin = TimeOrigin.HOST_OBSERVED
            domain_id = "host.monotonic"
        return SignalFrame(
            schema="fluctara.frame.v1",
            frame_type="signal",
            frame_id=f"{self._stream_id}:{sequence}",
            stream_id=self._stream_id,
            source=self._source,
            time=TimePoint(
                schema="fluctara.scientific-time.v1",
                role=role,
                origin=origin,
                domain_id=domain_id,
                epoch_id=self._epoch_id,
                ticks=ticks,
                sequence=sequence,
                uncertainty_ns=self._uncertainty_ns,
            ),
            privacy_class=self._privacy_class,
            authorization_refs=self._authorization_refs,
            quality=list(quality),
            calibration_refs=[],
            transformation_refs=[],
            sampling_rate=self._sampling_rate,
            sample_count=sample_count,
            layout=SampleLayout.CHANNEL_MAJOR,
            channels=self._channels,
            samples=SamplePayload(
                encoding="float64",
                values=list(chain.from_iterable(channel_major)),
            ),
            missing=list(missing),
        )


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


def _is_ibi_channel(measure_id: str, unit_ucum: str) -> bool:
    m = measure_id.lower()
    u = unit_ucum.lower()
    return any(tok in m for tok in ("rr", "ibi", "interbeat")) and u in {"ms", "s"}


def _is_eeg_channel(measure_id: str, unit_ucum: str) -> bool:
    m = measure_id.lower()
    u = unit_ucum.lower()
    return "eeg" in m or "potential" in m or u in {"uv", "µv"}


def signal_frame_to_device_data(frame: SignalFrame) -> dict[str, Any]:
    """Project a canonical frame for modality-aware coordinator and HTTP consumers."""

    rate = frame.sampling_rate.numerator_hz / frame.sampling_rate.denominator
    all_channels = signal_frame_channels(frame)
    eeg_channels: list[list[int | float]] = []
    rr_intervals_ms: list[float] = []
    for descriptor, values in zip(frame.channels, all_channels, strict=True):
        if _is_ibi_channel(descriptor.measure_id, descriptor.unit_ucum):
            scale = 1000.0 if descriptor.unit_ucum.lower() == "s" else 1.0
            for raw in values:
                ibi_ms = float(raw) * scale
                if 200.0 <= ibi_ms <= 3000.0:
                    rr_intervals_ms.append(ibi_ms)
        elif _is_eeg_channel(descriptor.measure_id, descriptor.unit_ucum):
            eeg_channels.append(values)

    projected: dict[str, Any] = {
        "frame": frame.model_dump(mode="json", by_alias=True),
        "eeg_channels": eeg_channels,
        "sample_rate": rate,
        "timestamp": frame.time.ticks / 1_000_000_000,
    }
    if rr_intervals_ms:
        projected["hr_rr_ms"] = rr_intervals_ms[-1]
        projected["rr_intervals_ms"] = rr_intervals_ms
    return projected


__all__ = [
    "SignalChannel",
    "SignalFrameFactory",
    "exact_sampling_rate",
    "signal_frame_channels",
    "signal_frame_to_device_data",
]
