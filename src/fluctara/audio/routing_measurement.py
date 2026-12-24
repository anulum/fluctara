# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multichannel Routing Measurement
"""Deterministic probes and transfer-matrix analysis for physical audio routes."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from typing import Final, Literal

import numpy as np
import numpy.typing as npt

from fluctara.contracts.audio_routing import (
    AudioRoutingInventory,
    AudioRoutingPlan,
    AudioRoutingReceipt,
    CheckState,
    RouteObservation,
    RoutingCheck,
    RoutingMode,
    audio_routing_digest,
)

FloatArray = npt.NDArray[np.float64]

_MINIMUM_DB = -320.0
_MAXIMUM_DB = 320.0
_AUTHORITY: Final[
    Literal[
        "measured routing only; not acoustic pressure, hearing safety, tolerability, or efficacy"
    ]
] = "measured routing only; not acoustic pressure, hearing safety, tolerability, or efficacy"


class AudioRoutingMeasurementError(ValueError):
    """Raised when probe arrays cannot produce bounded routing evidence."""


@dataclass(frozen=True)
class ProbeSlot:
    """Location and waveform identity for one output-channel probe."""

    output_channel: int
    start_frame: int
    samples: FloatArray


@dataclass(frozen=True)
class ProbeSignal:
    """Exact multichannel stimulus and its non-overlapping probe slots."""

    samples: FloatArray
    slots: tuple[ProbeSlot, ...]


def build_probe_signal(plan: AudioRoutingPlan) -> ProbeSignal:
    """Build a low-level band-limited stimulus with one slot per route.

    Parameters
    ----------
    plan : AudioRoutingPlan
        Prespecified endpoint, route, timing, and probe-level contract.

    Returns
    -------
    ProbeSignal
        Multichannel samples and the exact slot metadata used for analysis.
    """
    route_count = len(plan.routes)
    total_frames = (
        plan.pre_roll_frames
        + route_count * plan.probe_frames
        + max(0, route_count - 1) * plan.gap_frames
        + plan.tail_frames
    )
    stimulus = np.zeros((total_frames, plan.playback_channels), dtype=np.float64)
    slots: list[ProbeSlot] = []
    peak = 10.0 ** (plan.probe_level_dbfs / 20.0)
    for ordinal, route in enumerate(plan.routes):
        start = plan.pre_roll_frames + ordinal * (plan.probe_frames + plan.gap_frames)
        waveform = _probe_waveform(plan.probe_frames, plan.sample_rate, ordinal, peak)
        stimulus[start : start + plan.probe_frames, route.output_channel] = waveform
        slots.append(ProbeSlot(route.output_channel, start, waveform))
    return ProbeSignal(samples=stimulus, slots=tuple(slots))


def analyse_routing_capture(
    plan: AudioRoutingPlan,
    probe: ProbeSignal,
    capture: FloatArray,
    *,
    launch_offset_frames: int,
) -> tuple[RouteObservation, ...]:
    """Measure route identity, latency, gain, headroom, SNR and crosstalk.

    Parameters
    ----------
    plan : AudioRoutingPlan
        Prespecified routing and acceptance contract.
    probe : ProbeSignal
        Exact stimulus returned by :func:`build_probe_signal`.
    capture : FloatArray
        Two-dimensional capture array ordered as frames by capture channels.
    launch_offset_frames : int
        Capture-clock frame at which playback was launched.

    Returns
    -------
    tuple[RouteObservation, ...]
        One measured observation for every declared route.

    Notes
    -----
    ``AudioRoutingMeasurementError`` — If array dimensions, values, or clock
    alignment cannot be analysed.
    """
    _validate_arrays(plan, probe, capture, launch_offset_frames)
    observations: list[RouteObservation] = []
    search_padding = plan.launch_uncertainty_frames + int(
        np.ceil(plan.thresholds.maximum_round_trip_latency_ms * plan.sample_rate / 1_000.0)
    )
    for route, slot in zip(plan.routes, probe.slots, strict=True):
        predicted = launch_offset_frames + slot.start_frame
        search_start = max(0, predicted - plan.launch_uncertainty_frames)
        search_stop = min(
            capture.shape[0],
            predicted + search_padding + plan.probe_frames,
        )
        if search_stop - search_start < plan.probe_frames:
            gains = [0.0] * plan.capture_channels
            starts = [predicted] * plan.capture_channels
        else:
            gains = []
            starts = []
            for capture_channel in range(plan.capture_channels):
                start, gain = _best_aligned_gain(
                    capture[search_start:search_stop, capture_channel],
                    slot.samples,
                )
                starts.append(search_start + start)
                gains.append(gain)
        detected = int(np.argmax(np.abs(gains))) if gains else None
        primary_start = starts[detected] if detected is not None else predicted
        reference_energy = float(np.dot(slot.samples, slot.samples))
        aligned_gains = [
            float(
                np.dot(
                    _aligned_segment(
                        capture,
                        primary_start,
                        plan.probe_frames,
                        capture_channel,
                    ),
                    slot.samples,
                )
                / reference_energy
            )
            for capture_channel in range(plan.capture_channels)
        ]
        primary_gain = aligned_gains[detected] if detected is not None else 0.0
        gain_db = _amplitude_db(abs(primary_gain))
        swapped = detected != route.capture_channel
        segment = _aligned_segment(capture, primary_start, plan.probe_frames, detected)
        baseline = _aligned_segment(
            capture,
            primary_start - plan.probe_frames,
            plan.probe_frames,
            detected,
        )
        snr_db = _ratio_db(_rms(segment), _rms(baseline))
        dropped = (
            gain_db < plan.thresholds.minimum_route_gain_db
            or snr_db < plan.thresholds.minimum_route_snr_db
        )
        peak = float(np.max(np.abs(segment))) if segment.size else 0.0
        peak_dbfs = _amplitude_db(peak)
        headroom_db = -peak_dbfs
        competitors = [abs(gain) for index, gain in enumerate(aligned_gains) if index != detected]
        crosstalk_db = _ratio_db(abs(primary_gain), max(competitors, default=0.0))
        latency_frames = primary_start - predicted
        observations.append(
            RouteObservation(
                output_channel=route.output_channel,
                expected_capture_channel=route.capture_channel,
                detected_capture_channel=detected,
                physical_output_id=route.physical_output_id,
                physical_capture_id=route.physical_capture_id,
                round_trip_latency_frames=latency_frames,
                round_trip_latency_ms=latency_frames * 1_000.0 / plan.sample_rate,
                gain_db=gain_db,
                peak_dbfs=peak_dbfs,
                headroom_db=headroom_db,
                snr_db=snr_db,
                crosstalk_rejection_db=crosstalk_db,
                capture_gain_db=tuple(_amplitude_db(abs(gain)) for gain in aligned_gains),
                dropped=dropped,
                swapped=swapped,
                clipped=peak >= 0.999,
            )
        )
    return tuple(observations)


def build_routing_receipt(
    plan: AudioRoutingPlan,
    inventory: AudioRoutingInventory,
    post_run_inventory: AudioRoutingInventory,
    probe: ProbeSignal,
    capture: FloatArray,
    *,
    launch_offset_frames: int,
    started_at: datetime,
    completed_at: datetime,
    toolchain_sha256: str,
    raw_capture_retained: bool,
) -> AudioRoutingReceipt:
    """Build the digest-bound aggregate receipt for one completed probe.

    Parameters
    ----------
    plan : AudioRoutingPlan
        Prespecified routing plan.
    inventory : AudioRoutingInventory
        Endpoint observations before and after the probe.
    post_run_inventory : AudioRoutingInventory
        Endpoint observations before and after the probe.
    probe : ProbeSignal
        Exact emitted stimulus and captured samples.
    capture : FloatArray
        Exact emitted stimulus and captured samples.
    launch_offset_frames : int
        Playback launch position on the capture clock.
    started_at : datetime
        Offset-aware execution boundaries.
    completed_at : datetime
        Offset-aware execution boundaries.
    toolchain_sha256 : str
        Digest of the measurement implementation and runtime versions.
    raw_capture_retained : bool
        Whether explicit private raw-capture custody was requested and completed.

    Returns
    -------
    AudioRoutingReceipt
        Immutable measurements, aggregate checks, hashes, and verdict.
    """
    routes = analyse_routing_capture(
        plan,
        probe,
        capture,
        launch_offset_frames=launch_offset_frames,
    )
    disconnected = not _same_device(inventory, post_run_inventory)
    checks = _routing_checks(plan, inventory, routes, disconnected)
    passed = (
        not disconnected
        and all(check.state is CheckState.PASSED for check in checks)
        and all(not route.dropped and not route.swapped and not route.clipped for route in routes)
    )
    return AudioRoutingReceipt(
        schema_version="fluctara.audio-routing-receipt.v1",
        plan_id=plan.plan_id,
        plan_sha256=audio_routing_digest(plan),
        started_at=started_at,
        completed_at=completed_at,
        inventory=inventory,
        post_run_inventory_sha256=audio_routing_digest(post_run_inventory),
        stimulus_sha256=array_sha256(probe.samples),
        capture_sha256=array_sha256(capture),
        toolchain_sha256=toolchain_sha256,
        launch_offset_frames=launch_offset_frames,
        routes=routes,
        checks=checks,
        raw_capture_retained=raw_capture_retained,
        downmix_applied=False,
        fallback_activated=False,
        disconnected=disconnected,
        passed=passed,
        authority=_AUTHORITY,
    )


def array_sha256(samples: FloatArray) -> str:
    """Hash an array using an explicit little-endian float32 projection.

    Parameters
    ----------
    samples : FloatArray
        Finite one- or two-dimensional audio samples.

    Returns
    -------
    str
        Shape-bound lowercase SHA-256 digest.

    Raises
    ------
    AudioRoutingMeasurementError
        If the array is non-finite or has an unsupported dimension.
    """
    if samples.ndim not in {1, 2} or not np.all(np.isfinite(samples)):
        raise AudioRoutingMeasurementError("audio samples must be finite one- or two-dimensional")
    projected = np.ascontiguousarray(samples, dtype="<f4")
    shape = np.asarray(projected.shape, dtype="<u8").tobytes()
    return hashlib.sha256(shape + projected.tobytes()).hexdigest()


def _probe_waveform(frames: int, sample_rate: int, ordinal: int, peak: float) -> FloatArray:
    """Generate a windowed frequency sweep for one probe channel at the requested peak."""
    time_s = np.arange(frames, dtype=np.float64) / sample_rate
    duration_s = frames / sample_rate
    start_hz = 240.0 + 137.0 * ordinal
    stop_hz = min(sample_rate * 0.40, 4_800.0 + 211.0 * ordinal)
    slope = (stop_hz - start_hz) / duration_s
    phase = 2.0 * np.pi * (start_hz * time_s + 0.5 * slope * np.square(time_s))
    window = np.square(np.sin(np.pi * (np.arange(frames, dtype=np.float64) + 0.5) / frames))
    waveform = np.sin(phase) * window
    maximum = float(np.max(np.abs(waveform)))
    return np.asarray(waveform * (peak / maximum), dtype=np.float64)


def _validate_arrays(
    plan: AudioRoutingPlan,
    probe: ProbeSignal,
    capture: FloatArray,
    launch_offset_frames: int,
) -> None:
    """Check playback and capture array dimensions and the launch offset against the plan."""
    if probe.samples.ndim != 2 or probe.samples.shape[1] != plan.playback_channels:
        raise AudioRoutingMeasurementError("probe channel count does not match its plan")
    if len(probe.slots) != len(plan.routes):
        raise AudioRoutingMeasurementError("probe slot count does not match its route graph")
    if capture.ndim != 2 or capture.shape[1] != plan.capture_channels:
        raise AudioRoutingMeasurementError("capture channel count does not match its plan")
    if capture.shape[0] < plan.probe_frames or not np.all(np.isfinite(capture)):
        raise AudioRoutingMeasurementError("capture is too short or contains non-finite samples")
    if launch_offset_frames < 0:
        raise AudioRoutingMeasurementError("launch offset cannot be negative")


def _best_aligned_gain(segment: FloatArray, reference: FloatArray) -> tuple[int, float]:
    """Find the strongest absolute cross-correlation and return its lag and signed gain."""
    valid = segment.size - reference.size + 1
    convolution_size = segment.size + reference.size - 1
    fft_size = 1 << (convolution_size - 1).bit_length()
    correlated = np.fft.irfft(
        np.fft.rfft(segment, fft_size) * np.fft.rfft(reference[::-1], fft_size),
        fft_size,
    )[:convolution_size]
    valid_correlation = correlated[reference.size - 1 : reference.size - 1 + valid]
    index = int(np.argmax(np.abs(valid_correlation)))
    reference_energy = float(np.dot(reference, reference))
    gain = float(valid_correlation[index] / reference_energy) if reference_energy > 0.0 else 0.0
    return index, gain


def _aligned_segment(
    capture: FloatArray,
    start: int,
    frames: int,
    channel: int | None,
) -> FloatArray:
    """Extract a capture window or return silence for an absent channel or invalid span."""
    if channel is None or start < 0 or start + frames > capture.shape[0]:
        return np.zeros(frames, dtype=np.float64)
    return capture[start : start + frames, channel]


def _routing_checks(
    plan: AudioRoutingPlan,
    inventory: AudioRoutingInventory,
    routes: tuple[RouteObservation, ...],
    disconnected: bool,
) -> tuple[RoutingCheck, ...]:
    """Compare measured routes and connection continuity with the routing plan’s limits."""
    thresholds = plan.thresholds
    latencies = [route.round_trip_latency_ms for route in routes]
    gains = [route.gain_db for route in routes]
    maximum_latency = max(latencies)
    minimum_latency = min(latencies)
    skew = maximum_latency - minimum_latency
    gain_spread = max(gains) - min(gains)
    minimum_snr = min(route.snr_db for route in routes)
    minimum_crosstalk = min(route.crosstalk_rejection_db for route in routes)
    minimum_headroom = min(route.headroom_db for route in routes)
    endpoint_match = (
        inventory.playback.sample_rate == plan.sample_rate
        and inventory.capture.sample_rate == plan.sample_rate
        and inventory.playback.channels == plan.playback_channels
        and inventory.capture.channels == plan.capture_channels
    )
    custody_ok = plan.mode is RoutingMode.SHARED or inventory.concurrent_playback_streams == 0
    return (
        _check("endpoint-format", endpoint_match, 1.0 if endpoint_match else 0.0, 1.0, "bool"),
        _check(
            "stream-custody",
            custody_ok,
            float(inventory.concurrent_playback_streams),
            0.0,
            "streams",
        ),
        _check(
            "round-trip-latency",
            minimum_latency >= 0.0 and maximum_latency <= thresholds.maximum_round_trip_latency_ms,
            maximum_latency,
            thresholds.maximum_round_trip_latency_ms,
            "ms",
        ),
        _check(
            "channel-skew",
            skew <= thresholds.maximum_channel_skew_ms,
            skew,
            thresholds.maximum_channel_skew_ms,
            "ms",
        ),
        _check(
            "gain-spread",
            gain_spread <= thresholds.maximum_gain_spread_db,
            gain_spread,
            thresholds.maximum_gain_spread_db,
            "db",
        ),
        _check(
            "route-snr",
            minimum_snr >= thresholds.minimum_route_snr_db,
            minimum_snr,
            thresholds.minimum_route_snr_db,
            "db",
        ),
        _check(
            "crosstalk-rejection",
            minimum_crosstalk >= thresholds.minimum_crosstalk_rejection_db,
            minimum_crosstalk,
            thresholds.minimum_crosstalk_rejection_db,
            "db",
        ),
        _check(
            "digital-headroom",
            minimum_headroom >= thresholds.minimum_headroom_db,
            minimum_headroom,
            thresholds.minimum_headroom_db,
            "db",
        ),
        _check(
            "device-continuity",
            not disconnected,
            0.0 if disconnected else 1.0,
            1.0,
            "bool",
        ),
    )


def _check(name: str, passed: bool, observed: float, limit: float, unit: str) -> RoutingCheck:
    """Record the outcome of a routing check with the observed value, limit and unit."""
    return RoutingCheck(
        name=name,
        state=CheckState.PASSED if passed else CheckState.FAILED,
        observed=observed,
        limit=limit,
        unit=unit,
    )


def _same_device(first: AudioRoutingInventory, second: AudioRoutingInventory) -> bool:
    """Compare playback and capture node names and object serials across inventories."""
    return (
        first.playback.node_name == second.playback.node_name
        and first.playback.object_serial == second.playback.object_serial
        and first.capture.node_name == second.capture.node_name
        and first.capture.object_serial == second.capture.object_serial
    )


def _rms(values: FloatArray) -> float:
    """Return the root mean square amplitude or zero for an empty capture window."""
    return float(np.sqrt(np.mean(np.square(values)))) if values.size else 0.0


def _amplitude_db(value: float) -> float:
    """Convert linear amplitude to decibels within the measurement bounds."""
    if value <= 0.0:
        return _MINIMUM_DB
    return max(_MINIMUM_DB, min(_MAXIMUM_DB, 20.0 * float(np.log10(value))))


def _ratio_db(numerator: float, denominator: float) -> float:
    """Convert an amplitude ratio to bounded decibels and handle nonpositive inputs."""
    if numerator <= 0.0:
        return _MINIMUM_DB
    if denominator <= 0.0:
        return _MAXIMUM_DB
    return max(
        _MINIMUM_DB,
        min(_MAXIMUM_DB, 20.0 * float(np.log10(numerator / denominator))),
    )


__all__ = [
    "AudioRoutingMeasurementError",
    "ProbeSignal",
    "ProbeSlot",
    "analyse_routing_capture",
    "array_sha256",
    "build_probe_signal",
    "build_routing_receipt",
]
