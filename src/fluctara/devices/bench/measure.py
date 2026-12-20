# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Measurement
"""Pure measurement functions for device bench captures.

Inputs are primitives: per-packet device counters on the host clock,
connection lifecycle events and per-channel sample values. Counter, rate and
jitter arithmetic is exact (integers and fractions), so a measurement never
depends on floating-point rounding. Nothing here decides a pass or a fail; the
limits and their cited sources belong to the bench procedures.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from itertools import pairwise
from statistics import median

from fluctara.contracts.device_bench import LifecycleEvent, LifecycleKind
from fluctara.contracts.timing_qualification import MAX_WIRE_INTEGER

NS_PER_S = 1_000_000_000
_LOSS_EVENTS = frozenset({LifecycleKind.DISCONNECTED, LifecycleKind.PERMISSION_LOST})
_RECOVERY_EVENTS = frozenset({LifecycleKind.CONNECTED, LifecycleKind.RECONNECTED})


@dataclass(frozen=True)
class PacketCounter:
    """One packet's device counter and sample count on the host clock.

    Attributes
    ----------
    host_receive_ns : int
        Host monotonic receive time of the packet, in nanoseconds.
    counter : int
        The device's sequence counter for the packet's first sample, modulo the
        counter modulus.
    sample_count : int
        Number of samples the packet carries.
    """

    host_receive_ns: int
    counter: int
    sample_count: int


@dataclass(frozen=True)
class CounterAnalysis:
    """Continuity of a packet stream reconstructed from its device counters.

    Attributes
    ----------
    first_sample_index : tuple[int, ...]
        Unwrapped index of each packet's first sample, relative to the first packet.
    received_samples : int
        Samples actually carried by the packets.
    expected_samples : int
        Samples the counters say were produced between the first and last sample.
    lost_samples : int
        Samples the counters say were produced but never received.
    gap_spans : tuple[tuple[int, int], ...]
        ``(offset, length)`` of each lost run, in sample indices.
    backward_steps : int
        Packets that repeated or preceded already received samples.
    """

    first_sample_index: tuple[int, ...]
    received_samples: int
    expected_samples: int
    lost_samples: int
    gap_spans: tuple[tuple[int, int], ...]
    backward_steps: int


@dataclass(frozen=True)
class ArrivalJitter:
    """Packet arrival deviation from the declared sampling clock.

    Attributes
    ----------
    deviations_ns : tuple[int, ...]
        Each inter-arrival interval minus the interval its samples should take.
    p99_abs_ns : int
        Nearest-rank 99th percentile of the absolute deviations.
    max_abs_ns : int
        Largest absolute deviation.
    """

    deviations_ns: tuple[int, ...]
    p99_abs_ns: int
    max_abs_ns: int


@dataclass(frozen=True)
class ReconnectSummary:
    """Connection losses and recoveries in a capture's lifecycle.

    Attributes
    ----------
    losses : int
        Disconnect and permission-loss events.
    recoveries : int
        Outages ended by a connect or reconnect event.
    unrecovered : int
        Outages still open at the end of the capture.
    max_recovery_ns : int | None
        Longest outage that recovered, from its first loss; ``None`` when none did.
    """

    losses: int
    recoveries: int
    unrecovered: int
    max_recovery_ns: int | None


def analyse_counters(
    packets: Sequence[PacketCounter],
    *,
    modulus: int,
    samples_per_count: int,
    declared_rate: Fraction,
) -> CounterAnalysis:
    """Reconstruct sample continuity from wrapping device counters.

    A counter step is ambiguous by whole multiples of ``modulus``; the step
    nearest to the count the elapsed host time implies at the declared rate is
    chosen, so a gap longer than one counter wrap is still measured, and a step
    back (a repeated or reordered packet) is told apart from a near-full wrap.

    Parameters
    ----------
    packets : Sequence[PacketCounter]
        Packets in arrival order.
    modulus : int
        Counter wrap modulus, at least 2.
    samples_per_count : int
        Samples per counter increment: 1 for a per-sample counter, the packet
        size for a per-packet counter.
    declared_rate : Fraction
        Declared sampling rate in hertz.

    Returns
    -------
    CounterAnalysis
        Reconstructed indices, losses, gaps and backward steps.

    Raises
    ------
    ValueError
        When there are no packets or a parameter is out of range.
    """
    if not packets:
        raise ValueError("counter analysis needs at least one packet")
    if modulus < 2:
        raise ValueError("counter modulus must be at least 2")
    if samples_per_count < 1 or declared_rate <= 0:
        raise ValueError("samples_per_count and declared_rate must be positive")
    if any(packet.sample_count < 1 for packet in packets):
        raise ValueError("every packet needs a positive sample_count")
    indices = [0]
    gaps: list[tuple[int, int]] = []
    backward = 0
    for previous, current in pairwise(packets):
        raw = (current.counter - previous.counter) % modulus
        elapsed = (
            Fraction(current.host_receive_ns - previous.host_receive_ns)
            * declared_rate
            / (samples_per_count * NS_PER_S)
        )
        wraps = max(0, round((elapsed - raw) / modulus))
        step = min(
            (raw - modulus, raw + wraps * modulus),
            key=lambda candidate: (abs(candidate - elapsed), candidate < 0),
        )
        start = indices[-1] + step * samples_per_count
        gap = start - (indices[-1] + previous.sample_count)
        if gap > 0:
            gaps.append((indices[-1] + previous.sample_count, gap))
        elif gap < 0:
            backward += 1
        indices.append(start)
    end = max(index + packet.sample_count for index, packet in zip(indices, packets, strict=True))
    return CounterAnalysis(
        first_sample_index=tuple(indices),
        received_samples=sum(packet.sample_count for packet in packets),
        expected_samples=end - indices[0],
        lost_samples=sum(length for _, length in gaps),
        gap_spans=tuple(gaps),
        backward_steps=backward,
    )


def rate_error_ppb(
    packets: Sequence[PacketCounter],
    analysis: CounterAnalysis,
    declared_rate: Fraction,
) -> int:
    """Return the measured sampling-rate error against the declared rate, in ppb.

    The measured rate is the exact least-squares slope of each packet's last
    sample index against its host receive time, so a stationary transport delay
    does not bias it.

    Parameters
    ----------
    packets : Sequence[PacketCounter]
        Packets in arrival order.
    analysis : CounterAnalysis
        Their counter reconstruction.
    declared_rate : Fraction
        Declared sampling rate in hertz.

    Returns
    -------
    int
        ``round((measured / declared - 1) * 1e9)``, half to even.

    Raises
    ------
    ValueError
        When fewer than two packets span a positive host time.
    """
    times = [packet.host_receive_ns for packet in packets]
    if len(times) < 2 or max(times) == min(times):
        raise ValueError("rate needs at least two packets spanning time")
    last = [
        index + packet.sample_count - 1
        for index, packet in zip(analysis.first_sample_index, packets, strict=True)
    ]
    count = len(times)
    sum_t, sum_s = sum(times), sum(last)
    numerator = count * sum(t * s for t, s in zip(times, last, strict=True)) - sum_t * sum_s
    denominator = count * sum(t * t for t in times) - sum_t * sum_t
    measured_hz = Fraction(numerator, denominator) * NS_PER_S
    return round((measured_hz / declared_rate - 1) * NS_PER_S)


def arrival_jitter(packets: Sequence[PacketCounter], declared_rate: Fraction) -> ArrivalJitter:
    """Return how far packet arrivals deviate from the declared sampling clock.

    Parameters
    ----------
    packets : Sequence[PacketCounter]
        Packets in arrival order.
    declared_rate : Fraction
        Declared sampling rate in hertz.

    Returns
    -------
    ArrivalJitter
        Per-interval deviations, nearest-rank p99 and maximum absolute deviation.

    Raises
    ------
    ValueError
        When fewer than two packets are given.
    """
    if len(packets) < 2:
        raise ValueError("arrival jitter needs at least two packets")
    deviations = tuple(
        round(
            (current.host_receive_ns - previous.host_receive_ns)
            - Fraction(current.sample_count * NS_PER_S) / declared_rate
        )
        for previous, current in pairwise(packets)
    )
    absolute = sorted(abs(value) for value in deviations)
    rank = -(-99 * len(absolute) // 100)
    return ArrivalJitter(
        deviations_ns=deviations,
        p99_abs_ns=absolute[rank - 1],
        max_abs_ns=absolute[-1],
    )


def reconnect_summary(events: Sequence[LifecycleEvent]) -> ReconnectSummary:
    """Pair each connection outage with its recovery.

    Consecutive loss events form one outage, timed from its first loss; a
    connect or reconnect ends it.

    Parameters
    ----------
    events : Sequence[LifecycleEvent]
        Lifecycle events in time order.

    Returns
    -------
    ReconnectSummary
        Loss, recovery and unrecovered counts and the longest recovered outage.
    """
    losses = recoveries = 0
    outage_start: int | None = None
    longest: int | None = None
    for event in events:
        if event.event in _LOSS_EVENTS:
            losses += 1
            if outage_start is None:
                outage_start = event.host_receive_ns
        elif event.event in _RECOVERY_EVENTS and outage_start is not None:
            recoveries += 1
            duration = event.host_receive_ns - outage_start
            longest = duration if longest is None else max(longest, duration)
            outage_start = None
    return ReconnectSummary(
        losses=losses,
        recoveries=recoveries,
        unrecovered=0 if outage_start is None else 1,
        max_recovery_ns=longest,
    )


def flatline_channels(channels: Mapping[str, Sequence[float]]) -> tuple[str, ...]:
    """Return the channels whose values never change, in sorted order.

    Parameters
    ----------
    channels : Mapping[str, Sequence[float]]
        Sample values per channel identifier.

    Returns
    -------
    tuple[str, ...]
        Identifiers of exactly constant channels.

    Raises
    ------
    ValueError
        When a channel has no samples.
    """
    flat = []
    for channel_id, values in channels.items():
        if not values:
            raise ValueError(f"channel {channel_id} has no samples")
        if min(values) == max(values):
            flat.append(channel_id)
    return tuple(sorted(flat))


def saturated_samples(values: Sequence[float], *, lower: float, upper: float) -> int:
    """Count samples at or beyond either converter rail.

    Parameters
    ----------
    values : Sequence[float]
        Sample values in the channel's unit.
    lower : float
        The converter's lower and upper full-scale values in the same unit.
    upper : float
        The converter's lower and upper full-scale values in the same unit.

    Returns
    -------
    int
        Number of samples at or below ``lower`` or at or above ``upper``.

    Raises
    ------
    ValueError
        When ``lower`` is not below ``upper``.
    """
    if not lower < upper:
        raise ValueError("lower rail must be below upper rail")
    return sum(1 for value in values if value <= lower or value >= upper)


def square_wave_levels(values: Sequence[float]) -> tuple[float, float]:
    """Return the low and high plateau levels of a square-wave test signal.

    Samples below the midpoint of the extremes form the low plateau and samples
    above it the high plateau; each level is its plateau's median, so isolated
    overshoot or edge samples do not move it.

    Parameters
    ----------
    values : Sequence[float]
        Sample values of one channel.

    Returns
    -------
    float
        Low plateau level.
    float
        High plateau level.

    Raises
    ------
    ValueError
        When the signal does not have two distinct levels.
    """
    if not values or min(values) == max(values):
        raise ValueError("square wave needs two levels")
    midpoint = (min(values) + max(values)) / 2
    low = [value for value in values if value < midpoint]
    high = [value for value in values if value > midpoint]
    return float(median(low)), float(median(high))


def square_wave_frequency_hz(values: Sequence[float], sample_rate: Fraction) -> float:
    """Return a square-wave test signal's frequency from its rising edges.

    Each rising crossing of the midpoint between the extremes is located by
    linear interpolation between the two samples around it; the frequency is
    the number of whole periods between the first and last crossing divided by
    their time apart.

    Parameters
    ----------
    values : Sequence[float]
        Sample values of one channel.
    sample_rate : Fraction
        Sampling rate in hertz.

    Returns
    -------
    float
        Frequency in hertz.

    Raises
    ------
    ValueError
        When the signal has fewer than two rising edges.
    """
    if not values or min(values) == max(values):
        raise ValueError("square wave needs two levels")
    midpoint = (min(values) + max(values)) / 2
    crossings = [
        index - 1 + (midpoint - before) / (after - before)
        for index, (before, after) in enumerate(pairwise(values), start=1)
        if before < midpoint <= after
    ]
    if len(crossings) < 2:
        raise ValueError("square wave needs two rising edges")
    return (len(crossings) - 1) * float(sample_rate) / (crossings[-1] - crossings[0])


def quantise(value: float, scale_exponent: int) -> int:
    """Return ``value / 10**scale_exponent`` rounded half to even.

    Negative exponents multiply by an exact integer power of ten, so decimal
    values such as 3750.0 at exponent -3 quantise without binary error.

    Parameters
    ----------
    value : float
        The measurement in its unit.
    scale_exponent : int
        Decimal exponent of one integer step.

    Returns
    -------
    int
        The integer measurement.

    Raises
    ------
    ValueError
        When the value is not finite or the result exceeds the wire integer bound.
    """
    if not math.isfinite(value):
        raise ValueError("quantise needs a finite value")
    step = int(10 ** abs(scale_exponent))
    scaled = value * step if scale_exponent <= 0 else value / step
    result = round(scaled)
    if abs(result) > MAX_WIRE_INTEGER:
        raise ValueError("quantised value exceeds the wire integer bound")
    return result


_UNDEFINED_DIRECTION_R = 1e-12


@dataclass(frozen=True)
class PhaseErrorSummary:
    """Circular distribution of closed-loop phase errors.

    Attributes
    ----------
    count : int
        Number of phase errors.
    circular_mean_rad : float | None
        Mean direction in radians; ``None`` when the errors cancel (no direction).
    resultant_length : float
        Mean resultant length R in [0, 1]; 1 means every error is identical.
    circular_sd_rad : float
        Circular standard deviation ``sqrt(-2 ln R)`` in radians; infinite when
        R is zero.
    abs_error_percentiles_rad : tuple[tuple[int, float], ...]
        ``(percent, value)`` nearest-rank percentiles of the absolute error
        wrapped into [0, pi].
    """

    count: int
    circular_mean_rad: float | None
    resultant_length: float
    circular_sd_rad: float
    abs_error_percentiles_rad: tuple[tuple[int, float], ...]


@dataclass(frozen=True)
class LatencySummary:
    """Nearest-rank summary of end-to-end latencies in nanoseconds.

    Attributes
    ----------
    count : int
        Number of latencies.
    median_ns : int
        Nearest-rank 50th, 95th and 99th percentiles and the maximum.
    p95_ns : int
        Nearest-rank 50th, 95th and 99th percentiles and the maximum.
    p99_ns : int
        Nearest-rank 50th, 95th and 99th percentiles and the maximum.
    max_ns : int
        Nearest-rank 50th, 95th and 99th percentiles and the maximum.
    """

    count: int
    median_ns: int
    p95_ns: int
    p99_ns: int
    max_ns: int


def phase_error_summary(
    errors_rad: Sequence[float],
    *,
    percentiles: Sequence[int] = (50, 90, 95, 99),
) -> PhaseErrorSummary:
    """Summarise closed-loop phase errors as a circular distribution.

    The mean direction and the mean resultant length R are taken from the mean
    of the unit vectors ``(cos e, sin e)``; the circular standard deviation is
    ``sqrt(-2 ln R)`` (Mardia, K. V. and Jupp, P. E., *Directional Statistics*,
    Wiley, 2000). A resultant length below 1e-12 has no mean direction.

    Parameters
    ----------
    errors_rad : Sequence[float]
        Phase errors in radians, any winding.
    percentiles : Sequence[int]
        Percentiles of the wrapped absolute error to report, each in 1..100.

    Returns
    -------
    PhaseErrorSummary
        The circular summary.

    Raises
    ------
    ValueError
        When there is no error, an error is not finite, or a percentile is out
        of range.
    """
    if not errors_rad:
        raise ValueError("phase error summary needs at least one error")
    if not all(math.isfinite(error) for error in errors_rad):
        raise ValueError("phase errors must be finite")
    if any(not 1 <= percent <= 100 for percent in percentiles):
        raise ValueError("percentiles must lie in 1..100")
    count = len(errors_rad)
    mean_cos = math.fsum(math.cos(error) for error in errors_rad) / count
    mean_sin = math.fsum(math.sin(error) for error in errors_rad) / count
    resultant = min(math.hypot(mean_cos, mean_sin), 1.0)
    has_direction = resultant >= _UNDEFINED_DIRECTION_R
    wrapped = sorted(abs(math.atan2(math.sin(error), math.cos(error))) for error in errors_rad)
    return PhaseErrorSummary(
        count=count,
        circular_mean_rad=math.atan2(mean_sin, mean_cos) if has_direction else None,
        resultant_length=resultant,
        circular_sd_rad=math.sqrt(-2.0 * math.log(resultant)) if has_direction else math.inf,
        abs_error_percentiles_rad=tuple(
            (percent, wrapped[_nearest_rank(percent, count) - 1]) for percent in percentiles
        ),
    )


def latency_summary(latencies_ns: Sequence[int]) -> LatencySummary:
    """Summarise end-to-end latencies with nearest-rank percentiles.

    Parameters
    ----------
    latencies_ns : Sequence[int]
        Non-negative latencies in nanoseconds.

    Returns
    -------
    LatencySummary
        Count, median, 95th and 99th percentiles and maximum.

    Raises
    ------
    ValueError
        When there is no latency or one is negative.
    """
    if not latencies_ns:
        raise ValueError("latency summary needs at least one latency")
    if any(latency < 0 for latency in latencies_ns):
        raise ValueError("latencies must be non-negative")
    ordered = sorted(latencies_ns)
    count = len(ordered)
    return LatencySummary(
        count=count,
        median_ns=ordered[_nearest_rank(50, count) - 1],
        p95_ns=ordered[_nearest_rank(95, count) - 1],
        p99_ns=ordered[_nearest_rank(99, count) - 1],
        max_ns=ordered[-1],
    )


def _nearest_rank(percent: int, count: int) -> int:
    """Return the 1-based nearest rank ``ceil(percent * count / 100)``."""
    return -(-percent * count // 100)
