# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Synthetic heart and brain signals for the demonstration labs
"""Deterministic synthetic signals the demonstration labs analyse instead of a person's readings.

The labs exist to show what the analysis does without a sensor. The server makes their signal
from generator settings, so a demonstration request carries no body reading and needs no
biometric choice, and a reading cannot be passed off as a demonstration. The formulas are the
ones the app used in the browser (``simulateRrInterval``, ``simulateEegFrame``, ``evsSamples`` and
``pacSignal``), so the labs show the same curves as before.
"""

from __future__ import annotations

import math

EEG_BACKGROUND: tuple[tuple[float, float], ...] = (
    (3.0, 1.0),
    (7.0, 0.7),
    (11.0, 0.6),
    (21.0, 0.4),
    (38.0, 0.3),
)
"""Background oscillations (frequency in Hz, relative amplitude), one per EEG band."""


def simulated_rr_interval(coherence: float, t: float) -> float:
    """Return one synthetic R-R interval in milliseconds.

    High coherence gives a smooth 0.1 Hz oscillation around 60 beats per minute, the paced
    breathing pattern; low coherence adds a deterministic jitter derived from ``t``.

    Parameters
    ----------
    coherence : float
        Demonstration coherence; values outside 0–1 are clamped.
    t : float
        Step index (seconds in the lab).

    Returns
    -------
    float
        The interval in milliseconds, between 780 and 1220.
    """
    c = max(0.0, min(1.0, coherence))
    resonant = math.sin(2 * math.pi * 0.1 * t) * 120 * c
    hashed = math.sin(t * 127.1 + 311.7) * 43758.5453
    jitter = (hashed - math.floor(hashed) - 0.5) * 200 * (1 - c)
    return 1000 + resonant + jitter


def synthetic_eeg(
    actual_hz: float,
    sample_rate: float,
    count: int,
    start_sample: int,
    amplitude: float = 25.0,
    background_level: float = 8.0,
) -> list[float]:
    """Return ``count`` samples of a synthetic EEG voltage trace in microvolts.

    A sine at ``actual_hz`` over a fixed broadband background (:data:`EEG_BACKGROUND`);
    consecutive calls continue one waveform through ``start_sample``.

    Parameters
    ----------
    actual_hz : float
        Frequency of the dominant rhythm.
    sample_rate : float
        Samples per second.
    count : int
        Number of samples to return.
    start_sample : int
        Absolute index of the first sample.
    amplitude : float
        Amplitude of the dominant rhythm.
    background_level : float
        Scale of the background oscillations.

    Returns
    -------
    list[float]
        The samples.
    """
    samples: list[float] = []
    for i in range(count):
        t = (start_sample + i) / sample_rate
        value = amplitude * math.sin(2 * math.pi * actual_hz * t)
        for hz, weight in EEG_BACKGROUND:
            value += background_level * weight * math.sin(2 * math.pi * hz * t + hz)
        samples.append(value)
    return samples


def coupled_theta_gamma(
    theta_hz: float, gamma_hz: float, coupling: float, sample_rate: float, count: int
) -> list[float]:
    """Return ``count`` samples of a synthetic signal whose theta phase modulates its gamma.

    A unit theta sine plus a gamma sine of amplitude 0.5 whose envelope rises towards the theta
    peak by up to 90 % of its size at full coupling; at zero coupling the envelope is flat.

    Parameters
    ----------
    theta_hz : float
        Phase (theta) frequency.
    gamma_hz : float
        Amplitude (gamma) frequency.
    coupling : float
        Coupling strength; values outside 0–1 are clamped.
    sample_rate : float
        Samples per second.
    count : int
        Number of samples to return.

    Returns
    -------
    list[float]
        The samples, starting at time zero.
    """
    c = max(0.0, min(1.0, coupling))
    samples: list[float] = []
    for i in range(count):
        t = i / sample_rate
        theta_phase = 2 * math.pi * theta_hz * t
        envelope = 1 + c * 0.9 * (0.5 * (1 + math.sin(theta_phase)))
        gamma = math.sin(2 * math.pi * gamma_hz * t)
        samples.append(math.sin(theta_phase) + 0.5 * envelope * gamma)
    return samples


def synthetic_eeg_frame(t: float, samples: int = 300) -> list[float]:
    """Return one short synthetic EEG frame for the closed-loop demonstration.

    An alpha-like slow sinusoid plus a fixed ripple, deterministic in ``t`` so consecutive
    frames continue one trace.

    Parameters
    ----------
    t : float
        Step index of the frame.
    samples : int
        Samples in the frame.

    Returns
    -------
    list[float]
        The samples.
    """
    frame: list[float] = []
    for i in range(samples):
        phase = (t * samples + i) / 32
        frame.append(0.4 * math.sin(2 * math.pi * 0.04 * phase) + 0.1 * math.sin(phase))
    return frame
