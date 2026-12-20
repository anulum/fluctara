# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
"""Explicit native-rate profiles for audio quality assessment.

Profiles describe measurement support at the source rate. They never imply that
upsampling restores information absent from the source, and they never permit a
gratuitous programme conversion merely to obtain a different profile label.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AudioRateProfile:
    """One supported source-rate and true-peak observation contract."""

    name: str
    sample_rate_hz: int
    rate_family: str
    true_peak_oversampling_factor: int
    interpolated_rate_hz: int
    official_ebu_vector_scope: str

    def __post_init__(self) -> None:
        """Validate the sample rate, oversampling factor and resulting rate."""
        if self.sample_rate_hz <= 0 or self.true_peak_oversampling_factor <= 0:
            raise ValueError("rate and oversampling factor must be positive")
        if self.interpolated_rate_hz != (self.sample_rate_hz * self.true_peak_oversampling_factor):
            raise ValueError("interpolated rate must equal source rate times factor")


_PROFILES = {
    44_100: AudioRateProfile(
        name="compact-disc-family",
        sample_rate_hz=44_100,
        rate_family="44.1-kHz integer family",
        true_peak_oversampling_factor=4,
        interpolated_rate_hz=176_400,
        official_ebu_vector_scope="rate profile only; v5 corpus supplies 48 kHz vectors",
    ),
    48_000: AudioRateProfile(
        name="broadcast-family",
        sample_rate_hz=48_000,
        rate_family="48-kHz integer family",
        true_peak_oversampling_factor=4,
        interpolated_rate_hz=192_000,
        official_ebu_vector_scope="EBU Loudness Test Set v5.0 minimum-requirement vectors",
    ),
    88_200: AudioRateProfile(
        name="double-compact-disc-family",
        sample_rate_hz=88_200,
        rate_family="44.1-kHz integer family",
        true_peak_oversampling_factor=2,
        interpolated_rate_hz=176_400,
        official_ebu_vector_scope="rate profile only; v5 corpus supplies 48 kHz vectors",
    ),
    96_000: AudioRateProfile(
        name="double-broadcast-family",
        sample_rate_hz=96_000,
        rate_family="48-kHz integer family",
        true_peak_oversampling_factor=2,
        interpolated_rate_hz=192_000,
        official_ebu_vector_scope="rate profile only; v5 corpus supplies 48 kHz vectors",
    ),
    192_000: AudioRateProfile(
        name="quad-broadcast-family",
        sample_rate_hz=192_000,
        rate_family="48-kHz integer family",
        true_peak_oversampling_factor=1,
        interpolated_rate_hz=192_000,
        official_ebu_vector_scope="rate profile only; v5 corpus supplies 48 kHz vectors",
    ),
}

SUPPORTED_AUDIO_RATE_PROFILES = tuple(_PROFILES.values())


def audio_rate_profile(sample_rate_hz: int) -> AudioRateProfile:
    """Return the exact supported profile or fail closed for an undeclared rate."""
    try:
        return _PROFILES[sample_rate_hz]
    except KeyError as error:
        supported = ", ".join(str(rate) for rate in _PROFILES)
        message = f"unsupported audio quality rate; expected one of {supported} Hz"
        raise ValueError(message) from error
