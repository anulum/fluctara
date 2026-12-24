# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Rate Normalisation
"""Bring any device rate onto the common control rate without spectral damage.

Muse and Neurosity sample at 256 Hz, OpenBCI Cyton at 250, a wrist PPG at 25 — the
entrainment loop wants one rate. Polyphase resampling (``resample_poly``) with the
ratio reduced by its greatest common divisor keeps an anti-aliasing filter in the
loop, so downsampling does not fold high-frequency content back into the bands the
controller reads. An already-matching rate passes through untouched.
"""

from __future__ import annotations

from math import gcd
from typing import Any

import numpy as np
import numpy.typing as npt


def resample_to(
    signal: npt.NDArray[np.floating[Any]], source_rate: float, target_rate: float
) -> npt.NDArray[np.float64]:
    """Resample ``signal`` from ``source_rate`` to ``target_rate`` (polyphase).

    Parameters
    ----------
    signal : npt.NDArray[np.floating[Any]]
        One channel's samples.
    source_rate : float
        The signal's current sampling rate in hertz.
    target_rate : float
        The desired rate in hertz.

    Returns
    -------
    npt.NDArray[np.float64]
        The resampled signal; the same array (as ``float64``) when the rates match.

    Raises
    ------
    ValueError
        If either rate is not positive, or the rates are not an integer ratio.
    """
    from scipy.signal import resample_poly

    if source_rate <= 0.0 or target_rate <= 0.0:
        raise ValueError("sample rates must be positive")
    values = np.asarray(signal, dtype=np.float64)
    if source_rate == target_rate:
        return values
    if source_rate != int(source_rate) or target_rate != int(target_rate):
        raise ValueError("resampling requires integer sample rates")

    source = int(source_rate)
    target = int(target_rate)
    divisor = gcd(source, target)
    up = target // divisor
    down = source // divisor
    resampled: npt.NDArray[np.float64] = resample_poly(values, up, down).astype(np.float64)
    return resampled
