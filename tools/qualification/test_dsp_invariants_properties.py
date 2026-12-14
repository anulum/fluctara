# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Hypothesis property qualification for compiled DSP invariants
"""Exercise compiled audio, spectral, projection and eigensolver invariants."""

from __future__ import annotations

import math

import pytest
from fluctara_engine import (
    RustBinauralGenerator,
    RustHRVAnalyzer,
    py_clip_l2,
    py_symmetric_jacobi_eigen,
    py_welch_psd,
)
from hypothesis import example, given, settings
from hypothesis import strategies as st


@settings(max_examples=96, derandomize=True)
@example(carrier_hz=200.0, beat_hz=10.0, amplitude=0.0, phase_offset=0.0, num_samples=32)
@example(carrier_hz=432.0, beat_hz=7.83, amplitude=1.0, phase_offset=math.pi, num_samples=256)
@given(
    carrier_hz=st.floats(min_value=80.0, max_value=600.0, allow_nan=False, allow_infinity=False),
    beat_hz=st.floats(min_value=0.5, max_value=40.0, allow_nan=False, allow_infinity=False),
    amplitude=st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
    phase_offset=st.floats(
        min_value=-2.0 * math.pi, max_value=2.0 * math.pi, allow_nan=False, allow_infinity=False
    ),
    num_samples=st.integers(min_value=16, max_value=512),
)
def test_binaural_generator_stereo_bounds_and_determinism(
    carrier_hz: float,
    beat_hz: float,
    amplitude: float,
    phase_offset: float,
    num_samples: int,
) -> None:
    """Keep stereo output finite, bounded by amplitude and bit-reproducible."""
    first = RustBinauralGenerator(44100)
    second = RustBinauralGenerator(44100)
    left_a, right_a = first.generate(carrier_hz, beat_hz, amplitude, phase_offset, num_samples)
    left_b, right_b = second.generate(carrier_hz, beat_hz, amplitude, phase_offset, num_samples)

    assert len(left_a) == len(right_a) == num_samples
    assert list(left_a) == list(left_b)
    assert list(right_a) == list(right_b)
    limit = amplitude + 1e-12
    assert all(math.isfinite(sample) and abs(sample) <= limit for sample in left_a)
    assert all(math.isfinite(sample) and abs(sample) <= limit for sample in right_a)


@settings(max_examples=96, derandomize=True)
@example(signal=[0.0] * 64, gain=2.0)
@example(signal=[math.sin(2.0 * math.pi * 10.0 * i / 256.0) for i in range(128)], gain=3.0)
@given(
    signal=st.lists(
        st.floats(min_value=-50.0, max_value=50.0, allow_nan=False, allow_infinity=False),
        min_size=64,
        max_size=256,
    ),
    gain=st.floats(min_value=0.25, max_value=8.0, allow_nan=False, allow_infinity=False),
)
def test_welch_psd_non_negative_monotone_and_quadratic_scaling(
    signal: list[float], gain: float
) -> None:
    """Welch PSD keeps monotone frequencies, non-negative density and quadratic gain."""
    sample_rate = 256.0
    freqs, power = py_welch_psd(signal, sample_rate, segment_len=64, overlap=0.5)
    scaled_freqs, scaled_power = py_welch_psd(
        [sample * gain for sample in signal], sample_rate, segment_len=64, overlap=0.5
    )

    assert len(freqs) == len(power) > 0
    assert freqs == scaled_freqs
    assert freqs[0] >= 0.0
    assert freqs[-1] <= sample_rate / 2.0 + 1e-12
    assert all(
        math.isfinite(left) and math.isfinite(right) and left < right
        for left, right in zip(freqs, freqs[1:], strict=False)
    )
    assert all(math.isfinite(bin_power) and bin_power >= 0.0 for bin_power in power)
    expected = [bin_power * gain * gain for bin_power in power]
    assert scaled_power == pytest.approx(expected, rel=1e-9, abs=1e-9)


@settings(max_examples=96, derandomize=True)
@example(values=[0.0, 0.0, 0.0], bound=1.0)
@example(values=[3.0, 4.0], bound=2.5)
@given(
    values=st.lists(
        st.floats(min_value=-1e4, max_value=1e4, allow_nan=False, allow_infinity=False),
        min_size=1,
        max_size=32,
    ),
    bound=st.floats(min_value=1e-3, max_value=1e3, allow_nan=False, allow_infinity=False),
)
def test_l2_projection_norm_bound_and_idempotence(values: list[float], bound: float) -> None:
    """L2 ball projection is finite, norm-bounded, collinear and idempotent."""
    clipped = py_clip_l2(values, bound)
    reclipped = py_clip_l2(clipped, bound)

    assert len(clipped) == len(values)
    assert all(math.isfinite(item) for item in clipped)
    orig_norm = math.hypot(*values)
    clip_norm = math.hypot(*clipped)
    assert clip_norm <= bound * (1.0 + 1e-12) + 1e-12
    assert reclipped == pytest.approx(clipped, rel=1e-12, abs=1e-12)
    assert [item * orig_norm for item in clipped] == pytest.approx(
        [item * clip_norm for item in values], rel=1e-9, abs=1e-9
    )


@st.composite
def _symmetric_matrix(draw: st.DrawFn) -> tuple[int, list[float]]:
    """Build a finite real symmetric n x n row-major matrix for Jacobi eigen checks."""
    n = draw(st.integers(min_value=2, max_value=5))
    tri_len = n * (n + 1) // 2
    entries = draw(
        st.lists(
            st.floats(min_value=-100.0, max_value=100.0, allow_nan=False, allow_infinity=False),
            min_size=tri_len,
            max_size=tri_len,
        )
    )
    matrix = [0.0] * (n * n)
    idx = 0
    for row in range(n):
        for col in range(row, n):
            value = entries[idx]
            idx += 1
            matrix[row * n + col] = value
            matrix[col * n + row] = value
    return n, matrix


@settings(max_examples=96, derandomize=True)
@example(case=(2, [2.0, 1.0, 1.0, 2.0]))
@example(case=(3, [5.0, 0.0, 0.0, 0.0, 5.0, 0.0, 0.0, 0.0, 5.0]))
@given(case=_symmetric_matrix())
def test_symmetric_jacobi_eigen_reconstruction_and_orthogonality(
    case: tuple[int, list[float]],
) -> None:
    """Symmetric Jacobi eigendecomposition preserves trace, Frobenius norm and A*V = V*Lambda."""
    n, matrix = case

    eigenvalues, eigenvectors = py_symmetric_jacobi_eigen(matrix, n)
    assert len(eigenvalues) == n
    assert len(eigenvectors) == n * n
    assert all(math.isfinite(val) for val in eigenvalues)
    assert all(math.isfinite(val) for val in eigenvectors)

    trace = sum(matrix[i * n + i] for i in range(n))
    frob_sq = sum(val * val for val in matrix)
    assert sum(eigenvalues) == pytest.approx(trace, rel=1e-7, abs=1e-7)
    assert sum(val * val for val in eigenvalues) == pytest.approx(frob_sq, rel=1e-7, abs=1e-7)

    for col_a in range(n):
        for col_b in range(n):
            dot = sum(
                eigenvectors[row * n + col_a] * eigenvectors[row * n + col_b] for row in range(n)
            )
            expected_dot = 1.0 if col_a == col_b else 0.0
            assert dot == pytest.approx(expected_dot, rel=1e-7, abs=1e-7)

    for row in range(n):
        for col in range(n):
            av_rc = sum(matrix[row * n + k] * eigenvectors[k * n + col] for k in range(n))
            lv_rc = eigenvalues[col] * eigenvectors[row * n + col]
            assert av_rc == pytest.approx(lv_rc, rel=1e-6, abs=1e-6)


@settings(max_examples=64, derandomize=True)
@example(rr_intervals=[800.0 + (i % 7) * 5.0 for i in range(80)])
@given(
    rr_intervals=st.lists(
        st.floats(min_value=450.0, max_value=1300.0, allow_nan=False, allow_infinity=False),
        min_size=64,
        max_size=128,
    )
)
def test_hrv_analyzer_parseval_scale_marker_and_non_negative_bands(
    rr_intervals: list[float],
) -> None:
    """HRV analysis reports the Parseval marker and finite non-negative spectral power."""
    analyzer = RustHRVAnalyzer(capacity=256)
    for interval_ms in rr_intervals:
        analyzer.add_rr_interval(interval_ms)

    metrics = analyzer.analyze()
    assert metrics is not None
    assert metrics["psd_scale"] == "parseval_one_sided_hann_v2"
    for field in ("rmssd_ms", "sdnn_ms", "lf_power", "hf_power"):
        value = metrics[field]
        assert isinstance(value, float)
        assert math.isfinite(value) and value >= 0.0
