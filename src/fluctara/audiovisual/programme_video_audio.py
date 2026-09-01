# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme video audio evidence
"""Recover the binaural beat from decoded programme-video audio."""

from __future__ import annotations

import numpy as np
import numpy.typing as npt


class ProgrammeVideoAudioError(ValueError):
    """Raised when stereo evidence cannot support a beat measurement."""


def measure_interchannel_beat(
    left: npt.NDArray[np.float64],
    right: npt.NDArray[np.float64],
) -> float:
    """Recover the beat from unwrapped analytic inter-channel phase."""

    if left.shape != right.shape or left.size < 48_000 * 3:
        raise ProgrammeVideoAudioError(
            "beat measurement needs equal stereo channels at least three seconds long"
        )

    def analytic(signal: npt.NDArray[np.float64]) -> npt.NDArray[np.complex128]:
        spectrum = np.fft.fft(signal)
        multiplier = np.zeros(signal.size, dtype=np.float64)
        multiplier[0] = 1.0
        if signal.size % 2 == 0:
            multiplier[1 : signal.size // 2] = 2.0
            multiplier[signal.size // 2] = 1.0
        else:
            multiplier[1 : (signal.size + 1) // 2] = 2.0
        return np.fft.ifft(spectrum * multiplier)

    edge = 48_000
    a = analytic(left)[edge:-edge]
    b = analytic(right)[edge:-edge]
    difference = np.unwrap(np.angle(b) - np.angle(a))
    seconds = np.arange(difference.size, dtype=np.float64) / 48_000
    slope = float(np.polyfit(seconds, difference, 1)[0])
    return abs(slope) / (2.0 * np.pi)
