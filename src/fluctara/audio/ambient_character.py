# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — How much an ambient source changes over a session
"""Measure whether a source develops, which is not whether it repeats.

The generator provably does not repeat inside any session a listener could have
— `baseline.md` carries the 2^64 proof — and it equally provably does not
develop, because the mix coefficients that shape each kind are literals. Those
are different properties and only the second is a defect.

This module measures the second. It reports how much a source's level and timbre
move over the length of a session, and how that movement is distributed across
timescales. Natural soundscapes carry roughly 1/f modulation: something changes
at every scale from a second to an hour. A generator whose statistics are fixed
shows a flat level series and a modulation spectrum with no slope, and that is
exactly what a listener hears as lifeless.

Boundaries. These are descriptive figures about a signal, not a judgement about
how it sounds. A source with a wide level range is not thereby pleasant, and
nothing here measures whether an hour of it is worth listening to. What the
figures do is make "livelier" a claim that can be checked instead of asserted.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from fluctara.audio.ambient_stream import AmbientSpan, stream_source

#: Coarse window, in seconds, for the level and timbre series.
#:
#: Thirty seconds is long enough that a gust or a wave is inside one window
#: rather than between two, so what the series shows is the slow shape of a
#: session and not the fast texture that every source already has.
DEFAULT_WINDOW_SECONDS = 30.0

#: Hop, in seconds, for the fine envelope the modulation spectrum is taken from.
#:
#: Four hops a second resolves modulation up to 2 Hz, which covers the band a
#: listener perceives as movement rather than as tone.
DEFAULT_HOP_SECONDS = 0.25

#: Frequency band, in hertz, the modulation slope is fitted over.
MODULATION_BAND_HZ = (0.001, 1.0)

#: Fewest envelope points a slope may be fitted from.
#:
#: Below this the spectrum has too few bins for a fit to mean anything, and the
#: honest answer is that the span was too short to say — not a number.
MINIMUM_ENVELOPE_POINTS = 8

#: Fewest in-band spectrum points a slope may be fitted from, for the same reason.
MINIMUM_BAND_POINTS = 4


def variation(series: Iterable[float]) -> float:
    """Return a series' standard deviation as a fraction of its mean.

    Dimensionless on purpose: a level series and a centroid series are then
    comparable, and a source is not judged livelier merely for being louder.

    Parameters
    ----------
    series : Iterable[float]
        Successive window measurements.

    Returns
    -------
    float
        Standard deviation over mean, or 0.0 when the mean is zero.
    """
    values = np.asarray(list(series), dtype=np.float64)
    if values.size == 0 or values.mean() == 0.0:
        return 0.0
    return float(values.std() / values.mean())


def spectral_centroid_hz(block: npt.NDArray[np.float32], sample_rate_hz: int) -> float:
    """Return the amplitude-weighted mean frequency of one block.

    A single number for timbre. It moves when a source changes character — rain
    thickening from patter to hiss — and stays put when only the level changes,
    which is why it is reported beside the level rather than instead of it.

    Parameters
    ----------
    block : npt.NDArray[np.float32]
        Mono samples.
    sample_rate_hz : int
        Rate the block was rendered at.

    Returns
    -------
    float
        Centroid in hertz, or 0.0 for a silent block.
    """
    spectrum = np.abs(np.fft.rfft(block.astype(np.float64)))
    total = spectrum.sum()
    if total <= 0.0:
        return 0.0
    return float((spectrum * np.fft.rfftfreq(block.size, 1.0 / sample_rate_hz)).sum() / total)


def modulation_slope(envelope: Iterable[float], hop_seconds: float) -> float:
    """Return the log-log slope of an envelope's modulation spectrum.

    Fitted over :data:`MODULATION_BAND_HZ`. A stationary source gives a flat
    spectrum and a slope near zero; natural soundscapes sit near -1, meaning
    there is proportionally more movement the longer you wait. The figure is a
    description of where a source's variation lives, not a score.

    Parameters
    ----------
    envelope : Iterable[float]
        Successive short-window levels, evenly spaced.
    hop_seconds : float
        Spacing between those levels.

    Returns
    -------
    float
        Fitted slope, or 0.0 when the band holds too few points to fit.
    """
    values = np.asarray(list(envelope), dtype=np.float64)
    if values.size < MINIMUM_ENVELOPE_POINTS or hop_seconds <= 0.0:
        return 0.0
    centred = values - values.mean()
    power = np.abs(np.fft.rfft(centred)) ** 2
    freqs = np.fft.rfftfreq(centred.size, hop_seconds)
    low, high = MODULATION_BAND_HZ
    band = (freqs >= low) & (freqs <= high) & (power > 0.0)
    if int(band.sum()) < MINIMUM_BAND_POINTS:
        return 0.0
    slope, _ = np.polyfit(np.log10(freqs[band]), np.log10(power[band]), 1)
    return float(slope)


@dataclass(frozen=True)
class SourceCharacter:
    """What a source's level and timbre did over one measured span."""

    #: Windows the coarse series was taken over.
    windows: int
    #: Mean of the window level series.
    rms_mean: float
    #: Level variation, dimensionless.
    rms_variation: float
    #: Mean of the window centroid series, in hertz.
    centroid_mean_hz: float
    #: Timbre variation, dimensionless.
    centroid_variation: float
    #: Log-log slope of the fine envelope's modulation spectrum.
    modulation_slope: float


def characterise(
    span: AmbientSpan,
    window_seconds: float = DEFAULT_WINDOW_SECONDS,
    hop_seconds: float = DEFAULT_HOP_SECONDS,
) -> SourceCharacter:
    """Measure how much a source moves over a span.

    One pass. The stream is cut into hops for the fine envelope, and those same
    hops accumulate into coarse windows for the level and timbre series, so no
    sample is rendered or held twice and a session of any length is characterised
    without existing whole in memory.

    Parameters
    ----------
    span : AmbientSpan
        Which frames of which source version to measure.
    window_seconds : float
        Coarse window for the level and timbre series.
    hop_seconds : float
        Hop for the fine envelope the modulation slope is fitted from.

    Returns
    -------
    SourceCharacter
        The measured figures.

    Raises
    ------
    ValueError
        If a window or hop would be shorter than one frame, or a window would be
        shorter than a hop.
    """
    window_frames = int(window_seconds * span.sample_rate_hz)
    hop_frames = int(hop_seconds * span.sample_rate_hz)
    if hop_frames < 1 or window_frames < hop_frames:
        raise ValueError("window must cover at least one hop, and a hop at least one frame")
    levels: list[float] = []
    centroids: list[float] = []
    envelope: list[float] = []
    carry = np.empty(0, dtype=np.float32)
    window = np.empty(0, dtype=np.float32)
    for _, block in stream_source(span):
        carry = np.concatenate([carry, block])
        while carry.size >= hop_frames:
            hop, carry = carry[:hop_frames], carry[hop_frames:]
            envelope.append(float(np.sqrt(np.mean(hop.astype(np.float64) ** 2))))
            window = np.concatenate([window, hop])
            if window.size >= window_frames:
                levels.append(float(np.sqrt(np.mean(window.astype(np.float64) ** 2))))
                centroids.append(spectral_centroid_hz(window, span.sample_rate_hz))
                window = np.empty(0, dtype=np.float32)
    return SourceCharacter(
        windows=len(levels),
        rms_mean=float(np.mean(levels)) if levels else 0.0,
        rms_variation=variation(levels),
        centroid_mean_hz=float(np.mean(centroids)) if centroids else 0.0,
        centroid_variation=variation(centroids),
        modulation_slope=modulation_slope(envelope, hop_seconds),
    )
