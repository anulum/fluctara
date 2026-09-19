# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Rhythm delivery tests
"""Formula and validation tests for delivering a rhythm on an audible carrier."""

from __future__ import annotations

import numpy as np
import pytest

from fluctara.audio.rhythm_delivery import (
    CARRIER_MAX_HZ,
    CARRIER_MIN_HZ,
    DEFAULT_CARRIER_HZ,
    DELIVERIES,
    deliver,
    delivery_channels,
)

_T = np.arange(4000, dtype=np.float64) / 8000.0
_PHASE = 2 * np.pi * 10.0 * _T


def test_carrier_range_and_default_match_the_published_contract() -> None:
    """The carrier is adjustable from 100 Hz to 600 Hz and defaults to 432 Hz."""
    assert (CARRIER_MIN_HZ, DEFAULT_CARRIER_HZ, CARRIER_MAX_HZ) == (100, 432, 600)
    assert DELIVERIES == ("amplitude_modulation", "binaural")


def test_amplitude_modulation_is_one_channel_of_carrier_times_the_raised_rhythm() -> None:
    """The mono signal is ``sin(2πct) · ½(1 + sin φ)``."""
    signal = deliver(_T, carrier_hz=300.0, rhythm_phase=_PHASE, delivery="amplitude_modulation")
    expected = np.sin(2 * np.pi * 300.0 * _T) * 0.5 * (1.0 + np.sin(_PHASE))
    assert signal.shape == (1, _T.size)
    assert np.array_equal(signal[0], expected)


def test_binaural_delivery_adds_the_rhythm_phase_to_the_right_ear_only() -> None:
    """Left is the bare carrier and right is the carrier advanced by the rhythm phase."""
    signal = deliver(_T, carrier_hz=300.0, rhythm_phase=_PHASE, delivery="binaural")
    assert signal.shape == (2, _T.size)
    assert np.array_equal(signal[0], np.sin(2 * np.pi * 300.0 * _T))
    assert np.array_equal(signal[1], np.sin(2 * np.pi * 300.0 * _T + _PHASE))


def test_delivery_channels_counts_one_for_modulation_and_two_for_binaural() -> None:
    """Both carrier range ends are admitted."""
    assert (
        delivery_channels(
            carrier_hz=100,
            delivery="amplitude_modulation",
            highest_rhythm_hz=30.0,
            sample_rate=8000,
        )
        == 1
    )
    assert (
        delivery_channels(
            carrier_hz=600, delivery="binaural", highest_rhythm_hz=30.0, sample_rate=8000
        )
        == 2
    )


def test_delivery_channels_refuses_unknown_deliveries() -> None:
    """Isochronic and other deliveries are not part of this contract."""
    with pytest.raises(ValueError, match="delivery must be one of"):
        delivery_channels(
            carrier_hz=432, delivery="isochronic", highest_rhythm_hz=10.0, sample_rate=8000
        )


@pytest.mark.parametrize("carrier_hz", [99.0, 600.5, float("nan"), float("inf")])
def test_delivery_channels_refuses_carriers_outside_the_range(carrier_hz: float) -> None:
    """Carriers below 100 Hz, above 600 Hz or not finite are refused."""
    with pytest.raises(ValueError, match="carrier_hz must be between 100 Hz and 600 Hz"):
        delivery_channels(
            carrier_hz=carrier_hz, delivery="binaural", highest_rhythm_hz=10.0, sample_rate=8000
        )


def test_delivery_channels_refuses_a_rhythm_that_would_alias() -> None:
    """The carrier plus the fastest rhythm must stay below the Nyquist frequency."""
    with pytest.raises(ValueError, match="Nyquist"):
        delivery_channels(
            carrier_hz=600, delivery="binaural", highest_rhythm_hz=10.0, sample_rate=1220
        )
