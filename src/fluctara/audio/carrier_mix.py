# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multi-carrier mix rules
"""The per-carrier gain, phase and ramp rules of the compiled multi-carrier mixer.

``fluctara_engine.RustMultiCarrierMixer`` (``fluctara-rs/crates/fluctara-audio/src/mixer.rs``)
renders a whole buffer at once. Block renderers that must produce the same sound use these
rules instead:

* each carrier's amplitude is multiplied by ``master_amplitude / √n`` and by the linear
  form of :func:`iso226_compensation_db`, clamped to ``0.1 … 3``;
* carrier ``i`` starts at the golden-angle phase ``i · 2π(1 − 1/φ)``;
* a raised-cosine ramp ``½(1 − cos(π·k / ramp))`` fades each end.

The compensation is reproduced exactly as the compiled mixer applies it: it *attenuates*
carriers whose 40-phon equal-loudness level lies above that of 1 kHz, although equal
loudness needs the opposite. That sign is an open finding recorded in the internal TODO;
changing it here alone would make two renderers of the same request sound different.
"""

from __future__ import annotations

import math

import numpy as np

from fluctara.audio.block_render import Signal

#: ISO 226:2003 sound pressure level at 40 phon (frequency Hz, dB SPL), as in the mixer.
ISO226_40_PHON: tuple[tuple[float, float], ...] = (
    (20.0, 99.9),
    (50.0, 73.4),
    (100.0, 56.4),
    (200.0, 46.5),
    (400.0, 40.8),
    (500.0, 40.0),
    (800.0, 38.2),
    (1000.0, 40.0),
    (1500.0, 38.7),
    (2000.0, 35.5),
    (3000.0, 31.0),
    (4000.0, 27.0),
    (5000.0, 30.0),
    (8000.0, 41.5),
    (12500.0, 59.0),
)
GOLDEN_ANGLE = 2.0 * math.pi * (1.0 - 2.0 / (1.0 + math.sqrt(5.0)))


def iso226_compensation_db(frequency_hz: float) -> float:
    """Return the compiled mixer's per-carrier gain in dB: ``40 − SPL₄₀(f)``, interpolated."""
    table = ISO226_40_PHON
    frequency = min(max(frequency_hz, table[0][0]), table[-1][0])
    lower = max(index for index, (edge, _) in enumerate(table[:-1]) if edge <= frequency)
    (f0, spl0), (f1, spl1) = table[lower], table[lower + 1]
    return 40.0 - (spl0 + (frequency - f0) / (f1 - f0) * (spl1 - spl0))


def carrier_gain(frequency_hz: float) -> float:
    """Return the linear loudness gain of one carrier, clamped to ``0.1 … 3``."""
    linear = float(10.0 ** (iso226_compensation_db(frequency_hz) / 20.0))
    return min(max(linear, 0.1), 3.0)


def golden_phase(index: int) -> float:
    """Return the starting phase in radians of carrier ``index``."""
    return (GOLDEN_ANGLE * index) % (2.0 * math.pi)


def mixer_ramp_gain(start: int, stop: int, frames: int, ramp: int) -> Signal:
    """Return the mixer's raised-cosine fade of ``ramp`` samples for samples ``start`` to ``stop``.

    The ramp is clamped to half the render.
    """
    gain = np.ones(stop - start, dtype=np.float64)
    ramp = min(ramp, frames // 2)
    if ramp <= 0:
        return gain
    index = np.arange(start, stop, dtype=np.float64)
    head = index < ramp
    gain[head] = 0.5 * (1.0 - np.cos(np.pi * index[head] / ramp))
    tail = index >= frames - ramp
    gain[tail] = 0.5 * (1.0 - np.cos(np.pi * (frames - 1 - index[tail]) / ramp))
    return gain


__all__ = [
    "GOLDEN_ANGLE",
    "ISO226_40_PHON",
    "carrier_gain",
    "golden_phase",
    "iso226_compensation_db",
    "mixer_ramp_gain",
]
