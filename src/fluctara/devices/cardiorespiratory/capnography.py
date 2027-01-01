# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Nasal Capnography (EtCO2) and Advisory Hypocapnia Cadence Guard
"""Capnogram end-tidal CO2 extraction and advisory ``< 30 mmHg`` hypocapnia cadence ceiling.

Extracts nasal end-tidal carbon dioxide (``EtCO2`` in ``mmHg``) from caller-supplied
capnogram waveforms and computes a deterministic **advisory** breath-pacing cadence
ceiling whenever ``EtCO2`` falls below :data:`HYPOCAPNIA_ETCO2_THRESHOLD_MMHG`
(``30.0 mmHg`` default; guaranteed ``effective_bpm <= requested_bpm``).

Notes
-----
This module operates strictly on caller-supplied numeric capnograms and scalar
``EtCO2`` measurements; it implements no serial or LSL hardware reader, so all
hardware profiles in :data:`CAPNOGRAPHY_DEVICE_PROFILES` carry
``qualification_status="NOT_INTEGRATED"``.

:func:`evaluate_hypocapnia_guard` is an advisory computation invoked by the caller
or REST route; it does not directly interlock hardware breath-pacing actuators,
and callers may supply an explicit ``threshold_mmhg`` within ``(0, 120] mmHg``.
Healthy resting normocapnic ``EtCO2`` is typically ``35–45 mmHg``, whereas values
below ``30 mmHg`` indicate hyperventilation-associated hypocapnia.

References
----------
- Lumb, A. B. (2016). *Nunn's Applied Respiratory Physiology* (8th ed.).
  Elsevier (normal resting arterial and end-tidal PCO2 range: 35–45 mmHg).
- Ito, H., Kanno, I., Ibaraki, M., Hatazawa, J., & Miura, S. (2003). Changes in
  human cerebral blood flow and cerebral blood volume during hypercapnia and
  hypocapnia measured by positron emission tomography. *Journal of Cerebral
  Blood Flow & Metabolism*, 23(6), 665–670. doi:10.1097/01.WCB.0000067721.64998.F5
- Meuret, A. E., Wilhelm, F. H., Ritz, T., & Roth, W. T. (2008). Feedback of
  end-tidal pCO2 as a therapeutic approach for panic disorder. *Journal of
  Psychiatric Research*, 42(7), 560–568. doi:10.1016/j.jpsychires.2007.06.005
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy.signal import find_peaks

HYPOCAPNIA_ETCO2_THRESHOLD_MMHG = 30.0
"""Default EtCO2 threshold (mmHg; normocapnia 35–45 mmHg) below which cadence slowdown advises."""

DEFAULT_HYPOCAPNIA_MAX_BPM = 6.0
"""Default advisory upper cadence ceiling (breaths/min) when the hypocapnia guard triggers."""

MIN_SAFE_PACING_BPM = 4.0
"""Lower cadence floor (breaths/min) applied without ever accelerating ``requested_bpm``."""


@dataclass(frozen=True)
class CapnographyDeviceProfile:
    """Descriptor for one nasal capnography (``EtCO2``) sensor family."""

    profile_id: str
    display_name: str
    nominal_rate_hz: float
    transport: str
    qualification_status: str = "NOT_INTEGRATED"


CAPNOGRAPHY_DEVICE_PROFILES: tuple[CapnographyDeviceProfile, ...] = (
    CapnographyDeviceProfile(
        profile_id="nonin_lifesense",
        display_name="Nonin LifeSense II / RespSense Capnograph",
        nominal_rate_hz=20.0,
        transport="serial_or_lsl_local",
        qualification_status="NOT_INTEGRATED",
    ),
    CapnographyDeviceProfile(
        profile_id="masimo_nomoline",
        display_name="Masimo NomoLine ISA Capnograph",
        nominal_rate_hz=20.0,
        transport="serial_or_lsl_local",
        qualification_status="NOT_INTEGRATED",
    ),
    CapnographyDeviceProfile(
        profile_id="medtronic_microstream",
        display_name="Medtronic Microstream Capnostream",
        nominal_rate_hz=20.0,
        transport="serial_or_lsl_local",
        qualification_status="NOT_INTEGRATED",
    ),
)
"""Nasal capnography hardware reference profiles (transport not integrated)."""


@dataclass(frozen=True)
class CapnographySummary:
    """Extracted end-tidal CO2 and breath-rate metrics from a capnogram waveform.

    Attributes
    ----------
    etco2_mmhg : float
        Median end-tidal CO2 peak across detected breaths in ``mmHg``.
    min_co2_mmhg : float
        Minimum inspired CO2 baseline in ``mmHg``.
    respiratory_rate_bpm : float
        Median breath rate in breaths/min (``0.0`` if fewer than two peaks found).
    breath_count : int
        Number of valid expiratory plateaus/peaks detected.
    peak_times_s : tuple[float, ...]
        Timestamps in seconds of each detected end-tidal peak.
    """

    etco2_mmhg: float
    min_co2_mmhg: float
    respiratory_rate_bpm: float
    breath_count: int
    peak_times_s: tuple[float, ...]


@dataclass(frozen=True)
class HypocapniaGuardDecision:
    """Deterministic advisory pacing-cadence ceiling derived from measured ``EtCO2``.

    Attributes
    ----------
    etco2_mmhg : float
        Evaluated end-tidal CO2 in ``mmHg``.
    requested_bpm : float
        Requested target breath-pacing cadence in breaths/min.
    effective_bpm : float
        Advisory target breath-pacing cadence ceiling (guaranteed
        ``effective_bpm <= requested_bpm``).
    guard_triggered : bool
        ``True`` when ``etco2_mmhg < threshold_mmhg``.
    pacing_slowdown_required : bool
        ``True`` whenever advisory cadence slowdown or ceiling clamping applies.
    reason : str
        Caller-safe explanation of the advisory guard outcome.
    """

    etco2_mmhg: float
    requested_bpm: float
    effective_bpm: float
    guard_triggered: bool
    pacing_slowdown_required: bool
    reason: str


def analyse_capnogram(
    co2_mmhg: Sequence[float],
    *,
    sampling_rate_hz: float,
) -> CapnographySummary:
    """Extract end-tidal CO2 (``EtCO2``) and respiratory rate from a capnogram series.

    Parameters
    ----------
    co2_mmhg : Sequence[float]
        Non-negative CO2 partial pressure waveform in ``mmHg`` (length ``>= 8``).
    sampling_rate_hz : float
        Positive finite sampling frequency in hertz.

    Returns
    -------
    CapnographySummary
        Median ``EtCO2``, inspired baseline minimum, breath count, and rate.

    Raises
    ------
    ValueError
        When waveform length ``< 8``, ``sampling_rate_hz <= 0``, or any sample is
        non-finite, negative, or exceeds ``120.0 mmHg``.
    """
    if len(co2_mmhg) < 8:
        raise ValueError("co2_mmhg waveform must contain at least 8 samples.")
    if not math.isfinite(sampling_rate_hz) or sampling_rate_hz <= 0.0:
        raise ValueError("sampling_rate_hz must be positive and finite.")

    arr = np.asarray(co2_mmhg, dtype=np.float64)
    if not np.all(np.isfinite(arr)) or float(np.min(arr)) < 0.0 or float(np.max(arr)) > 120.0:
        raise ValueError("co2_mmhg values must be finite and within [0.0, 120.0] mmHg.")

    min_val = float(np.min(arr))
    max_val = float(np.max(arr))
    prominence = max(5.0, 0.25 * (max_val - min_val))
    min_distance = max(1, int(round(0.8 * sampling_rate_hz)))
    peaks, _ = find_peaks(arr, distance=min_distance, prominence=prominence)

    peak_times = tuple(float(idx) / sampling_rate_hz for idx in peaks)
    if len(peaks) == 0:
        etco2 = max_val
        rate_bpm = 0.0
    else:
        etco2 = float(np.median(arr[peaks]))
        if len(peak_times) >= 2:
            intervals = np.diff(np.asarray(peak_times, dtype=np.float64))
            rate_bpm = 60.0 / float(np.median(intervals))
        else:
            rate_bpm = 0.0

    return CapnographySummary(
        etco2_mmhg=etco2,
        min_co2_mmhg=min_val,
        respiratory_rate_bpm=rate_bpm,
        breath_count=int(len(peaks)),
        peak_times_s=peak_times,
    )


def evaluate_hypocapnia_guard(
    etco2_mmhg: float,
    requested_bpm: float,
    *,
    threshold_mmhg: float = HYPOCAPNIA_ETCO2_THRESHOLD_MMHG,
    slowdown_cap_bpm: float = DEFAULT_HYPOCAPNIA_MAX_BPM,
    slowdown_factor: float = 0.75,
) -> HypocapniaGuardDecision:
    """Compute an advisory slowed target-cadence ceiling when ``EtCO2`` drops below threshold.

    Parameters
    ----------
    etco2_mmhg : float
        Current end-tidal CO2 measurement in ``mmHg`` (``0.0 <= etco2 <= 120.0``).
    requested_bpm : float
        Requested target breath-pacing rate in breaths per minute (``> 0.0``).
    threshold_mmhg : float
        Configured hypocapnia guard threshold in ``mmHg`` (default ``30.0``,
        below the ``35–45 mmHg`` resting normocapnic range).
    slowdown_cap_bpm : float
        Advisory upper cadence ceiling when the guard triggers (default ``6.0``).
    slowdown_factor : float
        Multiplicative slowdown applied to ``requested_bpm`` (``0 < factor < 1``).

    Returns
    -------
    HypocapniaGuardDecision
        Advisory effective cadence ceiling (always ``<= requested_bpm``) and telemetry.
        The explanation preserves the compared values and the returned limit so that
        rounding cannot make the threshold comparison or the pace appear inconsistent.

    Raises
    ------
    ValueError
        When any input parameter is non-finite or outside physiological bounds.
    """
    if not math.isfinite(etco2_mmhg) or not (0.0 <= etco2_mmhg <= 120.0):
        raise ValueError("etco2_mmhg must be finite and within [0.0, 120.0] mmHg.")
    if not math.isfinite(requested_bpm) or requested_bpm <= 0.0:
        raise ValueError("requested_bpm must be positive and finite.")
    if not math.isfinite(threshold_mmhg) or threshold_mmhg <= 0.0:
        raise ValueError("threshold_mmhg must be positive and finite.")
    if not math.isfinite(slowdown_cap_bpm) or slowdown_cap_bpm < MIN_SAFE_PACING_BPM:
        raise ValueError(f"slowdown_cap_bpm must be finite and >= {MIN_SAFE_PACING_BPM} bpm.")
    if not math.isfinite(slowdown_factor) or not (0.0 < slowdown_factor < 1.0):
        raise ValueError("slowdown_factor must be strictly between 0.0 and 1.0.")

    if etco2_mmhg < threshold_mmhg:
        floor_bpm = min(MIN_SAFE_PACING_BPM, requested_bpm)
        slowed = max(floor_bpm, min(slowdown_cap_bpm, requested_bpm * slowdown_factor))
        return HypocapniaGuardDecision(
            etco2_mmhg=etco2_mmhg,
            requested_bpm=requested_bpm,
            effective_bpm=slowed,
            guard_triggered=True,
            pacing_slowdown_required=True,
            reason=(
                f"EtCO2 ({etco2_mmhg} mmHg) is below the configured threshold "
                f"({threshold_mmhg} mmHg). The advisory limit is {slowed} breaths per minute."
            ),
        )

    return HypocapniaGuardDecision(
        etco2_mmhg=etco2_mmhg,
        requested_bpm=requested_bpm,
        effective_bpm=requested_bpm,
        guard_triggered=False,
        pacing_slowdown_required=False,
        reason="EtCO2 at or above configured threshold; requested advisory cadence unchanged.",
    )
