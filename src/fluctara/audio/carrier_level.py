# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The carrier level of a tonal render, measured on the samples it plays
"""Measure the level of a tonal render's carrier on the samples a listener hears.

A player that targets a level above the listener's hearing threshold (dB SL) needs the
level of the tone it plays. The tonal generators mix the carrier with modulated and beat
components and then peak-normalise the mix, so the carrier's level is not a request
parameter: it is measured here on the rendered signal, after the stream's peak scale.

Per channel, the sine-equivalent level ``√2 · RMS`` is taken in Hann-weighted 100 ms windows
over the first 10 s of the render (the slowest rhythm, 0.1 Hz, completes one cycle in that span),
and the loudest window counts. The taper keeps a carrier whose cycles do not fit a window whole
from reading above its amplitude, and the level is capped at the channel's sample peak, so it
never exceeds what the file carries. The **louder** channel is reported: a player that
attenuates to reach a target on that level leaves neither ear above it. Every component of a
channel lies within one auditory filter of the carrier for the tonal generators (beats and
modulation of at most 40 Hz), so this band level is the level that matters for a threshold.
"""

from __future__ import annotations

import math

import numpy as np

from fluctara.audio.pcm_stream import PcmWavStream

WINDOW_SECONDS = 0.1
"""Length of one measuring window."""

SPAN_SECONDS = 10.0
"""How much of the render is measured from its start."""


def carrier_level_dbfs(stream: PcmWavStream) -> float | None:
    """Return the carrier level of ``stream`` in dBFS, or ``None`` for a silent render.

    The level is the higher of the channels' loudest Hann-weighted sine-equivalent window levels,
    each capped at its channel's sample peak, measured on the scaled samples the file will carry;
    it never exceeds the render's output peak.

    Parameters
    ----------
    stream : PcmWavStream
        A measured stream; its block factory is read once more for the measured span.

    Returns
    -------
    float or None
        Level in dBFS, or ``None`` when every channel is silent throughout the measured span.
    """
    window = max(1, round(WINDOW_SECONDS * stream.sample_rate))
    span = min(stream.frame_count, max(window, round(SPAN_SECONDS * stream.sample_rate)))
    parts: list[np.ndarray] = []
    taken = 0
    blocks = stream.blocks()
    while taken < span:
        part = np.asarray(next(blocks)[:, : span - taken], dtype=np.float64)
        parts.append(part)
        taken += part.shape[1]
    samples = np.concatenate(parts, axis=1) * np.asarray(stream.scales)[:, np.newaxis]
    whole = (samples.shape[1] // window) * window
    windows = (
        samples[:, :whole].reshape(samples.shape[0], -1, window) if whole else samples[:, None]
    )
    # A Hann taper without its zero end points, so even a one-sample window has a weight.
    taper = np.hanning(windows.shape[2] + 2)[1:-1]
    weights = taper / taper.sum()
    loudest = np.sqrt(2.0 * np.sum(windows**2 * weights, axis=2)).max(axis=1)
    level = float(np.minimum(loudest, np.abs(samples).max(axis=1)).max())
    if level <= 0.0:
        return None
    return 20.0 * math.log10(level)
