# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Measurement Tests
"""Hand-derived tests for the pure device bench measurement functions.

Every expected value below is worked out in the comment beside it from the
synthetic input, never from the code under test.
"""

from __future__ import annotations

import math
from fractions import Fraction

import pytest

from fluctara.contracts.device_bench import LifecycleEvent, LifecycleKind
from fluctara.devices.bench.measure import (
    PacketCounter,
    analyse_counters,
    arrival_jitter,
    flatline_channels,
    latency_summary,
    phase_error_summary,
    quantise,
    rate_error_ppb,
    reconnect_summary,
    saturated_samples,
    square_wave_frequency_hz,
    square_wave_levels,
)

RATE_250 = Fraction(250)
PERIOD_250_NS = 4_000_000  # 1 / 250 Hz


def _packets(counters: list[int], times_ns: list[int], size: int) -> list[PacketCounter]:
    return [
        PacketCounter(host_receive_ns=time, counter=counter, sample_count=size)
        for counter, time in zip(counters, times_ns, strict=True)
    ]


def test_counter_wrap_without_loss_is_contiguous() -> None:
    # Modulus 256, one count per sample, 2 samples per packet:
    # 254,255 | 0,1 | 2,3 -> six contiguous samples across the wrap.
    """Counter wrap without loss is contiguous."""
    packets = _packets([254, 0, 2], [8_000_000, 16_000_000, 24_000_000], 2)
    analysis = analyse_counters(packets, modulus=256, samples_per_count=1, declared_rate=RATE_250)
    assert analysis.received_samples == 6
    assert analysis.expected_samples == 6
    assert analysis.lost_samples == 0
    assert analysis.gap_spans == ()
    assert analysis.backward_steps == 0
    assert analysis.first_sample_index == (0, 2, 4)


def test_counter_jump_reports_the_lost_span() -> None:
    # 0,1 | 2,3 | 6,7: samples 4 and 5 are missing -> one span (offset 4, length 2).
    """Counter jump reports the lost span."""
    packets = _packets([0, 2, 6], [8_000_000, 16_000_000, 32_000_000], 2)
    analysis = analyse_counters(packets, modulus=256, samples_per_count=1, declared_rate=RATE_250)
    assert analysis.lost_samples == 2
    assert analysis.gap_spans == ((4, 2),)
    assert analysis.expected_samples == 8
    assert analysis.received_samples == 6


def test_repeated_counter_is_a_backward_step_not_a_gap() -> None:
    # 0,1 | 2,3 | 2,3 again: the third packet repeats the second.
    """Repeated counter is a backward step not a gap."""
    packets = _packets([0, 2, 2], [8_000_000, 16_000_000, 16_100_000], 2)
    analysis = analyse_counters(packets, modulus=256, samples_per_count=1, declared_rate=RATE_250)
    assert analysis.backward_steps == 1
    assert analysis.lost_samples == 0


def test_host_time_resolves_a_gap_longer_than_one_wrap() -> None:
    # Counter 0 then 10 (one sample each), but 1.064 s passed = 266 samples at 250 Hz:
    # the counter advanced 266 = 10 + 256, so 265 samples were lost after sample 0.
    """Host time resolves a gap longer than one wrap."""
    packets = _packets([0, 10], [0, 1_064_000_000], 1)
    analysis = analyse_counters(packets, modulus=256, samples_per_count=1, declared_rate=RATE_250)
    assert analysis.first_sample_index == (0, 266)
    assert analysis.lost_samples == 265
    assert analysis.gap_spans == ((1, 265),)


def test_packet_counter_scales_by_samples_per_count() -> None:
    # A per-packet counter (one count per 12 samples), modulus 65536:
    # 7 -> 8 -> 10 means the packet with counter 9 (12 samples) was lost.
    """Packet counter scales by samples per count."""
    packets = _packets([7, 8, 10], [48_000_000, 96_000_000, 144_000_000], 12)
    analysis = analyse_counters(
        packets, modulus=65_536, samples_per_count=12, declared_rate=RATE_250
    )
    assert analysis.first_sample_index == (0, 12, 36)
    assert analysis.gap_spans == ((24, 12),)


def test_counter_analysis_refuses_unusable_inputs() -> None:
    """Counter analysis refuses unusable inputs."""
    with pytest.raises(ValueError, match="at least one packet"):
        analyse_counters([], modulus=256, samples_per_count=1, declared_rate=RATE_250)
    with pytest.raises(ValueError, match="modulus"):
        analyse_counters(
            _packets([0], [0], 1), modulus=1, samples_per_count=1, declared_rate=RATE_250
        )
    with pytest.raises(ValueError, match="sample_count"):
        analyse_counters(
            _packets([0], [0], 0), modulus=256, samples_per_count=1, declared_rate=RATE_250
        )
    with pytest.raises(ValueError, match="must be positive"):
        analyse_counters(
            _packets([0], [0], 1), modulus=256, samples_per_count=0, declared_rate=RATE_250
        )
    with pytest.raises(ValueError, match="must be positive"):
        analyse_counters(
            _packets([0], [0], 1), modulus=256, samples_per_count=1, declared_rate=Fraction(0)
        )


def test_rate_error_is_zero_for_an_exact_clock() -> None:
    """Rate error is zero for an exact clock."""
    times = [index * PERIOD_250_NS for index in range(1, 1001)]
    packets = _packets([index % 256 for index in range(1000)], times, 1)
    analysis = analyse_counters(packets, modulus=256, samples_per_count=1, declared_rate=RATE_250)
    assert rate_error_ppb(packets, analysis, RATE_250) == 0


def test_rate_error_measures_a_fast_clock_in_ppb() -> None:
    # Samples every 3_999_600 ns instead of 4_000_000 ns:
    # rate / 250 - 1 = 4_000_000 / 3_999_600 - 1 = 400 / 3_999_600 = 1.000100010e-4
    # -> 100_010.001 ppb -> 100_010.
    """Rate error measures a fast clock in ppb."""
    times = [index * 3_999_600 for index in range(1, 1001)]
    packets = _packets([index % 256 for index in range(1000)], times, 1)
    analysis = analyse_counters(packets, modulus=256, samples_per_count=1, declared_rate=RATE_250)
    assert rate_error_ppb(packets, analysis, RATE_250) == 100_010


def test_rate_error_needs_a_time_span() -> None:
    """Rate error needs a time span."""
    packets = _packets([0, 1], [5, 5], 1)
    analysis = analyse_counters(packets, modulus=256, samples_per_count=1, declared_rate=RATE_250)
    with pytest.raises(ValueError, match="two packets"):
        rate_error_ppb(packets, analysis, RATE_250)


def test_arrival_jitter_reports_nearest_rank_p99_and_maximum() -> None:
    # 2-sample packets at 250 Hz are due every 8 ms. Arrival deviations (ns) from that:
    # +1_000_000, -1_000_000, +3_000_000, 0  -> absolute 1e6, 1e6, 3e6, 0.
    # Nearest-rank p99 of 4 values = ceil(0.99 * 4) = 4th smallest = 3_000_000.
    """Arrival jitter reports nearest rank p99 and maximum."""
    times = [0, 9_000_000, 16_000_000, 27_000_000, 35_000_000]
    packets = _packets([0, 2, 4, 6, 8], times, 2)
    jitter = arrival_jitter(packets, RATE_250)
    assert jitter.deviations_ns == (1_000_000, -1_000_000, 3_000_000, 0)
    assert jitter.p99_abs_ns == 3_000_000
    assert jitter.max_abs_ns == 3_000_000


def test_arrival_jitter_needs_two_packets() -> None:
    """Arrival jitter needs two packets."""
    with pytest.raises(ValueError, match="two packets"):
        arrival_jitter(_packets([0], [0], 2), RATE_250)


def test_reconnect_summary_pairs_each_loss_with_its_recovery() -> None:
    """Reconnect summary pairs each loss with its recovery."""
    events = [
        LifecycleEvent(event=LifecycleKind.CONNECTED, host_receive_ns=0),
        LifecycleEvent(event=LifecycleKind.DISCONNECTED, host_receive_ns=1_000_000_000),
        LifecycleEvent(event=LifecycleKind.RECONNECTED, host_receive_ns=1_500_000_000),
        LifecycleEvent(event=LifecycleKind.PERMISSION_LOST, host_receive_ns=2_000_000_000),
    ]
    summary = reconnect_summary(events)
    assert summary.losses == 2
    assert summary.recoveries == 1
    assert summary.unrecovered == 1
    assert summary.max_recovery_ns == 500_000_000


def test_consecutive_losses_are_one_outage_timed_from_its_first_loss() -> None:
    # disconnected at 0, permission lost at 10, connected again at 50:
    # two loss events, one outage, recovered after 50 ns (from the first loss).
    """Consecutive losses are one outage timed from its first loss."""
    summary = reconnect_summary(
        [
            LifecycleEvent(event=LifecycleKind.DISCONNECTED, host_receive_ns=0),
            LifecycleEvent(event=LifecycleKind.PERMISSION_LOST, host_receive_ns=10),
            LifecycleEvent(event=LifecycleKind.CONNECTED, host_receive_ns=50),
        ]
    )
    assert (summary.losses, summary.recoveries, summary.unrecovered) == (2, 1, 0)
    assert summary.max_recovery_ns == 50


def test_reconnect_without_a_loss_is_not_a_recovery() -> None:
    """Reconnect without a loss is not a recovery."""
    summary = reconnect_summary(
        [LifecycleEvent(event=LifecycleKind.RECONNECTED, host_receive_ns=5)]
    )
    assert (summary.losses, summary.recoveries, summary.unrecovered) == (0, 0, 0)
    assert summary.max_recovery_ns is None


def test_flatline_channels_are_exactly_constant() -> None:
    """Flatline channels are exactly constant."""
    channels = {"O2": [1.0, 1.0, 1.0], "Fp1": [0.5, 0.5, 0.5], "C3": [0.0, 0.1, 0.0]}
    assert flatline_channels(channels) == ("Fp1", "O2")
    with pytest.raises(ValueError, match="no samples"):
        flatline_channels({"C3": []})


def test_saturated_samples_count_values_at_either_rail() -> None:
    # Rails at -187_500 and +187_500: values -187_500 and 187_500.1 are at a rail.
    """Saturated samples count values at either rail."""
    values = [-187_500.0, -10.0, 0.0, 187_499.9, 187_500.1]
    assert saturated_samples(values, lower=-187_500.0, upper=187_500.0) == 2
    with pytest.raises(ValueError, match="lower rail"):
        saturated_samples(values, lower=1.0, upper=1.0)


def _square_wave(low: float, high: float, period_samples: int, cycles: int) -> list[float]:
    half = period_samples // 2
    return ([low] * half + [high] * half) * cycles


def test_square_wave_levels_are_the_plateau_medians() -> None:
    # Low plateau -1875 uV, high plateau +1875 uV, plus one overshoot sample on each
    # plateau that the median ignores.
    """Square wave levels are the plateau medians."""
    values = _square_wave(-1875.0, 1875.0, 250, 4)
    values[10] = -1900.0
    values[200] = 1910.0
    low, high = square_wave_levels(values)
    assert (low, high) == (-1875.0, 1875.0)


def test_square_wave_frequency_from_rising_edges() -> None:
    # Period 250 samples at 250 Hz -> 1.0 Hz; four cycles give four rising edges.
    """Square wave frequency from rising edges."""
    values = _square_wave(-1875.0, 1875.0, 250, 4)
    assert math.isclose(square_wave_frequency_hz(values, RATE_250), 1.0, rel_tol=0, abs_tol=1e-12)
    # Period 124 samples -> rising edges every 124 samples -> 250 / 124 Hz.
    values = _square_wave(-1.0, 1.0, 124, 6)
    assert math.isclose(
        square_wave_frequency_hz(values, RATE_250), 250 / 124, rel_tol=0, abs_tol=1e-12
    )


def test_square_wave_measures_refuse_signals_without_two_levels() -> None:
    """Square wave measures refuse signals without two levels."""
    with pytest.raises(ValueError, match="two levels"):
        square_wave_levels([3.0, 3.0, 3.0])
    with pytest.raises(ValueError, match="two rising edges"):
        square_wave_frequency_hz(_square_wave(-1.0, 1.0, 250, 1), RATE_250)
    with pytest.raises(ValueError, match="two levels"):
        square_wave_frequency_hz([2.0, 2.0, 2.0], RATE_250)


@pytest.mark.parametrize(
    ("value", "scale_exponent", "expected"),
    [
        (3750.0, -3, 3_750_000),  # 3750 uV in nano-units of the unit
        (1.0000000004, -9, 1_000_000_000),  # 1.0000000004 -> 1_000_000_000.4 -> round
        (0.5, 0, 0),  # half to even
        (1.5, 0, 2),  # half to even
        (-2.5, 0, -2),  # half to even
        (125_000.0, 3, 125),  # 125_000 in thousands
    ],
)
def test_quantise_is_exact_for_decimal_scales(
    value: float, scale_exponent: int, expected: int
) -> None:
    """Quantise is exact for decimal scales."""
    assert quantise(value, scale_exponent) == expected


def test_quantise_refuses_non_finite_and_out_of_range_values() -> None:
    """Quantise refuses non finite and out of range values."""
    with pytest.raises(ValueError, match="finite"):
        quantise(math.nan, 0)
    with pytest.raises(ValueError, match="wire integer bound"):
        quantise(1e300, 0)


def test_identical_phase_errors_have_zero_circular_spread() -> None:
    # Every error 0.1 rad: mean resultant length R = 1, circular SD sqrt(-2 ln 1) = 0.
    """Identical phase errors have zero circular spread."""
    summary = phase_error_summary([0.1, 0.1, 0.1, 0.1])
    assert summary.count == 4
    assert summary.circular_mean_rad is not None
    assert math.isclose(summary.circular_mean_rad, 0.1, abs_tol=1e-12)
    assert math.isclose(summary.resultant_length, 1.0, abs_tol=1e-12)
    assert math.isclose(summary.circular_sd_rad, 0.0, abs_tol=1e-6)


def test_two_orthogonal_errors_give_the_textbook_circular_spread() -> None:
    # Errors 0 and pi/2: mean vector (1/2, 1/2), R = sqrt(1/2), mean direction pi/4,
    # circular SD = sqrt(-2 ln sqrt(1/2)) = sqrt(ln 2) = 0.8325546111576977.
    """Two orthogonal errors give the textbook circular spread."""
    summary = phase_error_summary([0.0, math.pi / 2])
    assert summary.circular_mean_rad is not None
    assert math.isclose(summary.circular_mean_rad, math.pi / 4, abs_tol=1e-12)
    assert math.isclose(summary.resultant_length, math.sqrt(0.5), abs_tol=1e-12)
    assert math.isclose(summary.circular_sd_rad, math.sqrt(math.log(2)), abs_tol=1e-12)


def test_opposed_errors_have_no_mean_direction() -> None:
    # Errors +pi/2 and -pi/2 cancel: R = 0, the mean direction is undefined and the
    # circular SD is unbounded.
    """Opposed errors have no mean direction."""
    summary = phase_error_summary([math.pi / 2, -math.pi / 2])
    assert summary.circular_mean_rad is None
    assert summary.resultant_length == pytest.approx(0.0, abs=1e-12)
    assert summary.circular_sd_rad == math.inf


def test_absolute_error_percentiles_wrap_and_use_nearest_rank() -> None:
    # 2*pi + 0.1 wraps to 0.1; -3.0 stays 3.0 in magnitude; 3.5 wraps to 3.5 - 2*pi.
    # Absolute wrapped errors sorted: 0.1, 2*pi - 3.5 (2.7832), 3.0, 3.0.
    # Nearest rank: p50 -> ceil(0.5 * 4) = 2nd -> 2*pi - 3.5; p90 -> 4th -> 3.0.
    """Absolute error percentiles wrap and use nearest rank."""
    summary = phase_error_summary([2 * math.pi + 0.1, -3.0, 3.5, 3.0], percentiles=(50, 90))
    p50, p90 = (
        dict(summary.abs_error_percentiles_rad)[50],
        dict(summary.abs_error_percentiles_rad)[90],
    )
    assert math.isclose(p50, 2 * math.pi - 3.5, abs_tol=1e-12)
    assert math.isclose(p90, 3.0, abs_tol=1e-12)


def test_phase_error_summary_refuses_unusable_input() -> None:
    """Phase error summary refuses unusable input."""
    with pytest.raises(ValueError, match="at least one"):
        phase_error_summary([])
    with pytest.raises(ValueError, match="finite"):
        phase_error_summary([0.0, math.nan])
    with pytest.raises(ValueError, match="percentiles"):
        phase_error_summary([0.0], percentiles=(0,))


def test_latency_summary_uses_nearest_rank() -> None:
    # Ten latencies 1..10 ms: p50 -> 5th smallest = 5 ms, p95 -> ceil(9.5) = 10th = 10 ms.
    """Latency summary uses nearest rank."""
    latencies = [value * 1_000_000 for value in (7, 1, 9, 3, 5, 2, 10, 4, 8, 6)]
    summary = latency_summary(latencies)
    assert summary.count == 10
    assert summary.median_ns == 5_000_000
    assert summary.p95_ns == 10_000_000
    assert summary.p99_ns == 10_000_000
    assert summary.max_ns == 10_000_000
    with pytest.raises(ValueError, match="at least one"):
        latency_summary([])
    with pytest.raises(ValueError, match="non-negative"):
        latency_summary([5, -1])
