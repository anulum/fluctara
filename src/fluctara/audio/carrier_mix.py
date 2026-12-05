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
rules instead (:mod:`fluctara.audio.lut_mixer` applies them sample for sample):

* each carrier's amplitude is multiplied by ``master_amplitude / √n`` and by its
  :func:`relative_loudness_gains` entry;
* carrier ``i`` starts at the golden-angle phase ``i · 2π(1 − 1/φ)``;
* a raised-cosine ramp ``½(1 − fast_sin(π·k / ramp + π/2))`` fades each end.

Each rule repeats the engine's arithmetic, including how it treats a frequency exactly on a
table point and a NaN, so the results are bit-identical.

Equal-loudness compensation boosts carriers the ear hears less well and attenuates those it
hears better, relative to the carrier needing the most boost, so no carrier is louder than
without compensation. Before 2026-09-13 the compiled mixer applied the opposite sign as an
absolute gain, attenuating low carriers by up to 20 dB and boosting 3–5 kHz carriers into
clipping.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Literal

import numpy as np
import numpy.typing as npt

from fluctara.audio.lut_oscillator import fast_sin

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

#: Maximum opt-in raised-cosine edge duration in milliseconds (100 ms = 4410 samples at 44.1 kHz).
MAX_EDGE_MS = 100.0

#: Carrier gain normalisation mode for stereo multi-carrier mixes.
MixNormalisationMode = Literal["rms", "peak_safe"]


def edge_samples_from_ms(edge_ms: float, sample_rate: int) -> int:
    """Convert a raised-cosine edge duration in milliseconds (0–100 ms) into sample frames.

    Uses half-up rounding ``floor(edge_ms * 1e-3 * sample_rate + 0.5)`` matching
    ``fluctara_audio::IsochronicGenerator::edge_samples_from_ms``.
    """
    if sample_rate <= 0:
        raise ValueError("sample_rate must be > 0")
    if not math.isfinite(edge_ms) or not (0.0 <= edge_ms <= MAX_EDGE_MS):
        raise ValueError("edge_ms must be finite and within [0.0, 100.0]")
    return int(math.floor(edge_ms * 1e-3 * sample_rate + 0.5))


def iso226_compensation_db(frequency_hz: float) -> float:
    """Return the boost in dB that ``frequency_hz`` needs to match 1 kHz: ``SPL₄₀(f) − 40``."""
    table = ISO226_40_PHON
    lowest, highest = table[0][0], table[-1][0]
    frequency = (
        frequency_hz if math.isnan(frequency_hz) else min(max(frequency_hz, lowest), highest)
    )
    # The engine interpolates in the first bracket containing the frequency; a NaN fits no
    # bracket and falls to the first one, which carries the NaN through.
    lower = next(
        (
            index
            for index in range(len(table) - 1)
            if table[index][0] <= frequency <= table[index + 1][0]
        ),
        0,
    )
    (f0, spl0), (f1, spl1) = table[lower], table[lower + 1]
    return (spl0 + (frequency - f0) / (f1 - f0) * (spl1 - spl0)) - 40.0


def carrier_gain(frequency_hz: float) -> float:
    """Return the absolute linear loudness gain of one carrier, clamped to ``0.1 … 3``."""
    linear = float(10.0 ** (iso226_compensation_db(frequency_hz) / 20.0))
    return min(max(linear, 0.1), 3.0)


def relative_loudness_gains(frequencies_hz: Sequence[float]) -> list[float]:
    """Return each carrier's gain divided by the largest gain in the mix.

    A single carrier keeps unity gain; the carrier needing most boost keeps unity and every
    other carrier is balanced below it. As in the engine, a NaN gain is skipped when the
    largest gain is found.
    """
    gains = [carrier_gain(frequency) for frequency in frequencies_hz]
    loudest = 0.0
    for gain in gains:
        loudest = max(loudest, gain)  # NaN compares false and is skipped, as with f64::max.
    if loudest <= 0.0:
        return gains
    return [gain / loudest for gain in gains]


def golden_phase(index: int) -> float:
    """Return the starting phase in radians of carrier ``index``."""
    return (GOLDEN_ANGLE * index) % (2.0 * math.pi)


def ramp_samples(ramp_seconds: float, sample_rate: int, frames: int) -> int:
    """Return the engine's fade length: ``ramp_seconds · sample_rate`` truncated, within half."""
    product = ramp_seconds * sample_rate
    if not product > 0.0:
        return 0
    return min(int(product) if math.isfinite(product) else frames, frames // 2)


def mixer_ramp_gain(start: int, stop: int, frames: int, ramp: int) -> npt.NDArray[np.float32]:
    """Return the mixer's 32-bit fade of ``ramp`` samples for samples ``start`` to ``stop``.

    Sample ``i`` of the head and sample ``frames − 1 − i`` of the tail are scaled by
    ``½(1 − fast_sin(π·i/ramp + π/2))``; the ramp is clamped to half the render.
    """
    gain = np.ones(stop - start, dtype=np.float32)
    ramp = min(ramp, frames // 2)
    if ramp <= 0:
        return gain
    index = np.arange(start, stop, dtype=np.int64)
    step = np.where(index < ramp, index, frames - 1 - index)
    faded = step < ramp
    theta = np.pi * step[faded].astype(np.float64) * (1.0 / ramp)
    gain[faded] = (0.5 * (1.0 - fast_sin(theta + math.pi / 2).astype(np.float64))).astype(
        np.float32
    )
    return gain


__all__ = [
    "GOLDEN_ANGLE",
    "ISO226_40_PHON",
    "MAX_EDGE_MS",
    "MixNormalisationMode",
    "carrier_gain",
    "edge_samples_from_ms",
    "golden_phase",
    "iso226_compensation_db",
    "mixer_ramp_gain",
    "ramp_samples",
    "relative_loudness_gains",
]
