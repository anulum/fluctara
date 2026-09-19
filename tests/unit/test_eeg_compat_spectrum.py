# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EEG compatibility spectrum tests
"""The pure-Python EEG spectrum used without the Rust engine.

Without the engine the service used to report band powers from a curve centred on the
target frequency and the target itself as the peak. The Python path now computes the same
Hann-windowed spectrum as the Rust ``EEGProcessor``; these tests pin it against known
signals and, when the engine is installed, against the engine itself.
"""

from __future__ import annotations

import math

import pytest

from fluctara.api.v1 import eeg_compat
from fluctara.api.v1.eeg_compat import (
    EEGCompatibilityService,
    _spectrum_band_powers,
    _spectrum_peak_frequency,
)


def _sine(frequency_hz: float, n: int = 256, sample_rate: int = 256) -> list[float]:
    """Return ``n`` samples of a unit sine at ``frequency_hz``."""
    return [math.sin(2 * math.pi * frequency_hz * i / sample_rate) for i in range(n)]


@pytest.mark.parametrize(
    ("frequency_hz", "band"),
    [(2.0, "delta"), (6.0, "theta"), (10.0, "alpha"), (20.0, "beta"), (40.0, "gamma")],
)
def test_a_pure_tone_puts_its_power_in_its_band(frequency_hz: float, band: str) -> None:
    """A sine at a bin centre is the dominant band and the peak."""
    powers = _spectrum_band_powers(_sine(frequency_hz), 256)
    assert max(powers, key=lambda name: powers[name]) == band
    assert _spectrum_peak_frequency(_sine(frequency_hz), 256) == frequency_hz


def test_band_power_matches_a_direct_discrete_fourier_sum() -> None:
    """Band powers equal a direct DFT of the symmetric-Hann-windowed signal."""
    n = 256
    signal = [
        math.sin(2 * math.pi * 10.0 * i / n) + 0.3 * math.sin(2 * math.pi * 21.0 * i / n)
        for i in range(n)
    ]
    window = [0.5 * (1.0 - math.cos(2 * math.pi * i / (n - 1))) for i in range(n)]

    def bin_power(k: int) -> float:
        """Return |X_k|^2 / n^2 by summing the transform directly."""
        real = sum(signal[i] * window[i] * math.cos(2 * math.pi * k * i / n) for i in range(n))
        imag = sum(signal[i] * window[i] * math.sin(2 * math.pi * k * i / n) for i in range(n))
        return (real * real + imag * imag) / (n * n)

    powers = _spectrum_band_powers(signal, 256)
    assert powers["alpha"] == pytest.approx(sum(bin_power(k) for k in range(8, 13)), rel=1e-12)
    assert powers["beta"] == pytest.approx(sum(bin_power(k) for k in range(13, 30)), rel=1e-12)
    assert powers["gamma"] == pytest.approx(sum(bin_power(k) for k in range(30, 101)), rel=1e-12)
    assert powers["smr"] == pytest.approx(sum(bin_power(k) for k in range(12, 16)), rel=1e-12)


def test_peak_prefers_the_last_bin_on_ties() -> None:
    """Equal powers resolve to the highest frequency, as the Rust ``max_by`` does."""
    assert _spectrum_peak_frequency([0.0] * 256, 256) == 100.0


def test_a_14_hz_tone_is_beta_power_and_smr_power() -> None:
    """Power at 14 Hz counts as beta and as SMR, and SMR never becomes the dominant band."""
    powers = _spectrum_band_powers(_sine(14.0), 256)
    assert powers["beta"] > powers["alpha"] * 10
    assert powers["smr"] > 0.9 * powers["beta"]
    assert eeg_compat._dominant_band(powers) == "beta"


def test_every_bin_counts_in_exactly_one_primary_band() -> None:
    """Edge bins at 4, 8, 13 and 30 Hz belong to the upper band only."""
    n = 256
    broadband = [math.sin(float(i * i)) for i in range(n)]
    powers = _spectrum_band_powers(broadband, n)
    freqs, power = eeg_compat._power_spectrum(broadband, n)
    in_range = float(power[(freqs >= 0.5) & (freqs <= 100.0)].sum())
    primary = sum(powers[band] for band in eeg_compat._PRIMARY_BANDS)
    assert primary == pytest.approx(in_range, rel=1e-12)


def test_service_without_engine_uses_the_python_spectrum() -> None:
    """A service without the analyser reports the Python spectrum's numbers."""
    service = EEGCompatibilityService()
    service._engine = None
    signal = service._synthetic_signal(12.0)
    assert service._compute_band_powers(signal) == _spectrum_band_powers(signal, 256)
    assert service._compute_peak_frequency(signal) == _spectrum_peak_frequency(signal, 256)


def test_python_spectrum_matches_the_engine() -> None:
    """The Python spectrum equals the Rust analyser's band powers and peaks."""
    service = EEGCompatibilityService()
    if service._engine is None:
        pytest.skip("Rust engine not installed")
    for frequency_hz in (1.0, 4.0, 8.0, 10.0, 12.3, 13.0, 14.0, 15.0, 30.0, 40.0, 63.7, 99.0):
        signal = service._synthetic_signal(frequency_hz)
        engine = service._compute_band_powers(signal)
        python = _spectrum_band_powers(signal, 256)
        for band, value in engine.items():
            assert python[band] == pytest.approx(value, rel=1e-9, abs=1e-15)
        assert service._compute_peak_frequency(signal) == _spectrum_peak_frequency(signal, 256)


@pytest.mark.parametrize(
    ("frequency_hz", "band"),
    [(None, "alpha"), (0.2, "delta"), (6.0, "theta"), (13.0, "beta"), (150.0, "gamma")],
)
def test_target_band_uses_the_documented_limits(frequency_hz: float | None, band: str) -> None:
    """A target maps to its documented band, the nearest band outside them, or 10 Hz."""
    assert eeg_compat._target_band_for_frequency(frequency_hz) == band


def test_disconnect_stops_an_active_session() -> None:
    """Disconnecting during a session stops it and keeps its summary."""
    service = EEGCompatibilityService()
    assert service.connect_device("simulated") is True
    session_id = service.start_session(8.0, {"note": "x"})
    service.disconnect_device()
    assert service.is_recording() is False
    assert service.is_connected() is False
    summary = service.get_session_summary()
    assert summary is not None
    assert summary["session_id"] == session_id
    assert summary["is_active"] is False
    assert summary["simulated"] is True
