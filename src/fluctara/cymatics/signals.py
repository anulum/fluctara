# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatic signal samples and spectra
"""Exactly sampled tone examples and explicit-signal spectra with stable silence."""

from __future__ import annotations

from typing import Any, cast

import numpy as np

from fluctara.cymatics.contracts import OscilloscopeRequest, SpectrumRequest


def oscilloscope(req: OscilloscopeRequest) -> dict[str, Any]:
    """Return generated tone samples at exact i/sample_rate times.

    Parameters
    ----------
    req : OscilloscopeRequest
        Validated finite tones, matching optional signed weights, sample rate
        and duration. Default weights are equal; endpoint is excluded.

    Returns
    -------
    dict[str, Any]
        Samples, count, sample rate, actual peak/RMS and generated_tones source.
        Values describe an explicit example, not a measured user signal.
    """
    count = int(req.sample_rate * req.duration_ms / 1000)
    times = np.arange(count, dtype=np.float64) / req.sample_rate
    weights = (
        req.amplitudes
        if req.amplitudes is not None
        else [1 / len(req.frequencies)] * len(req.frequencies)
    )
    signal = np.zeros(count)
    for frequency, weight in zip(req.frequencies, weights, strict=True):
        signal += weight * np.sin(2.0 * np.pi * frequency * times)
    return {
        "type": "oscilloscope",
        "frequencies": req.frequencies,
        "samples": count,
        "sample_rate": req.sample_rate,
        "data": signal.tolist(),
        "peak": float(np.max(np.abs(signal))),
        "rms": float(np.sqrt(np.mean(signal**2))),
        "source": "generated_tones",
    }


def spectrum(req: SpectrumRequest) -> dict[str, Any]:
    """Return finite relative dB bins with truthful source and silence.

    Parameters
    ----------
    req : SpectrumRequest
        Validated exactly-one supplied PCM or generated-tone source and rate.

    Returns
    -------
    dict[str, Any]
        Frequency bins up to 20000 Hz and relative dB with a -240 floor.
        Zero PCM has no peak frequency and retains -240 dB peak magnitude.
        Generated examples use a one-second excluded-endpoint sample clock.
    """
    if req.signal is not None:
        signal = np.asarray(req.signal, dtype=np.float64)
        source = "supplied_signal"
    else:
        times = np.arange(req.sample_rate, dtype=np.float64) / req.sample_rate
        signal = np.zeros(req.sample_rate)
        for frequency in cast(list[float], req.frequencies):
            signal += np.sin(2.0 * np.pi * frequency * times)
        source = "generated_tones"
    magnitudes = np.abs(np.fft.rfft(signal))
    frequencies = np.fft.rfftfreq(len(signal), 1.0 / req.sample_rate)
    visible = frequencies <= 20000.0
    magnitudes = magnitudes[visible]
    frequencies = frequencies[visible]
    peak = float(np.max(magnitudes))
    if peak == 0.0:
        db = np.full(len(magnitudes), -240.0)
        peak_frequency: float | None = None
        peak_db = -240.0
    else:
        db = 20.0 * np.log10(np.maximum(magnitudes / peak, 1e-12))
        peak_index = int(np.argmax(magnitudes))
        peak_frequency = float(frequencies[peak_index])
        peak_db = float(db[peak_index])
    return {
        "type": "spectrum",
        "frequency_bins": frequencies.tolist(),
        "magnitude_db": db.tolist(),
        "peak_frequency": peak_frequency,
        "peak_magnitude_db": peak_db,
        "sample_rate": req.sample_rate,
        "source": source,
    }
