# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Dual-Band RIP Konno–Mead Phase Analysis
"""Konno–Mead dual-band thoracic and abdominal Respiratory Inductance Plethysmography (RIP).

Computes thoracoabdominal phase angle (``0°`` synchronous to ``180°`` paradoxical),
asynchrony index, paradoxical motion ratio, demeaned weighted thoracoabdominal sum,
and dominant breathing rate from caller-supplied numeric RIP waveforms.

Notes
-----
This module performs pure signal conditioning on numeric arrays supplied by the
caller; it implements no BLE or LSL hardware reader, so all hardware reference
profiles declared in :data:`RIP_DEVICE_PROFILES` carry
``qualification_status="NOT_INTEGRATED"``.

The :attr:`DualRipAnalysis.weighted_rip_sum` output carries the **same units as
the caller's input waveforms** (typically uncalibrated inductance or ADC units
when evaluated with the default ``0.5 / 0.5`` weights). It represents calibrated
physical tidal volume (e.g., ``L`` or ``mL``) only when channel gains and
ribcage/abdominal weights have been calibrated against a reference spirometer
or pneumotachograph via an isovolume manoeuvre or Qualitative Diagnostic
Calibration (QDC).

References
----------
- Konno, K., & Mead, J. (1967). Measurement of the separate volume changes of
  rib cage and abdomen during breathing. *Journal of Applied Physiology*,
  22(3), 407–422. doi:10.1152/jappl.1967.22.3.407
- Sackner, M. A., Watson, H., Belsito, A. S., Feinerman, D., Suarez, M.,
  Gonzalez, G., Bizousky, F., & Krieger, B. (1989). Calibration of respiratory
  inductive plethysmograph during natural breathing. *American Review of
  Respiratory Disease*, 140(1), 251–256. doi:10.1164/ajrccm/140.1.251
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy.signal import hilbert


@dataclass(frozen=True)
class RipDeviceProfile:
    """Descriptor for one dual-band or respiratory-effort sensor family.

    Attributes
    ----------
    profile_id : str
        Stable lowercase identifier.
    display_name : str
        Vendor and sensor family name.
    channels : tuple[str, ...]
        Expected respiratory effort channels.
    nominal_rate_hz : float
        Nominal sampling frequency in hertz.
    transport : str
        Required acquisition transport.
    qualification_status : str
        Honest transport-integration status (``"NOT_INTEGRATED"`` while no
        hardware reader exists in this module).
    """

    profile_id: str
    display_name: str
    channels: tuple[str, ...]
    nominal_rate_hz: float
    transport: str
    qualification_status: str = "NOT_INTEGRATED"


RIP_DEVICE_PROFILES: tuple[RipDeviceProfile, ...] = (
    RipDeviceProfile(
        profile_id="hexoskin_astroskin",
        display_name="Hexoskin / Astroskin Dual-Band RIP",
        channels=("thoracic_rip", "abdominal_rip"),
        nominal_rate_hz=128.0,
        transport="ble_local_or_lsl",
        qualification_status="NOT_INTEGRATED",
    ),
    RipDeviceProfile(
        profile_id="biosignalsplux_rip",
        display_name="biosignalsplux Dual RIP (OpenSignals LSL)",
        channels=("thoracic_rip", "abdominal_rip"),
        nominal_rate_hz=100.0,
        transport="lsl_local",
        qualification_status="NOT_INTEGRATED",
    ),
    RipDeviceProfile(
        profile_id="vernier_go_direct_rip",
        display_name="Vernier Go Direct Respiration Belt",
        channels=("thoracic_force", "abdominal_force"),
        nominal_rate_hz=20.0,
        transport="ble_local",
        qualification_status="NOT_INTEGRATED",
    ),
    RipDeviceProfile(
        profile_id="airofit_pro",
        display_name="Airofit PRO Respiratory Trainer",
        channels=("inspiratory_pressure", "expiratory_pressure"),
        nominal_rate_hz=50.0,
        transport="ble_local",
        qualification_status="NOT_INTEGRATED",
    ),
)
"""Reference dual-band RIP and respiratory-effort hardware profiles (transport not integrated)."""


@dataclass(frozen=True)
class DualRipAnalysis:
    """Konno–Mead dual-band thoracoabdominal phase and synchrony metrics.

    Attributes
    ----------
    phase_angle_deg : float
        Unsigned thoracoabdominal phase angle in ``[0.0, 180.0]`` degrees.
    signed_phase_deg : float
        Signed circular phase offset (thoracic minus abdominal) in ``(−180.0, 180.0]`` degrees.
    thoracoabdominal_asynchrony_index : float
        Normalised phase asynchrony ``phase_angle_deg / 180.0`` in ``[0.0, 1.0]``.
    paradox_ratio : float
        Fraction of sample intervals where thoracic and abdominal slopes oppose.
    breathing_rate_bpm : float
        Dominant respiratory frequency in breaths per minute inside ``[3.0, 90.0] bpm``
        (``0.0`` when no spectral bin falls inside the physiological band).
    weighted_rip_sum : tuple[float, ...]
        Demeaned Konno–Mead weighted thoracoabdominal displacement sum
        ``ribcage_weight * (T − mean(T)) + abdomen_weight * (A − mean(A))``,
        expressed in the caller's input waveform units (uncalibrated with default
        ``0.5 / 0.5`` weights; physical volume only after QDC or isovolume
        calibration against a spirometer).
    """

    phase_angle_deg: float
    signed_phase_deg: float
    thoracoabdominal_asynchrony_index: float
    paradox_ratio: float
    breathing_rate_bpm: float
    weighted_rip_sum: tuple[float, ...]


def analyse_dual_rip(
    thoracic: Sequence[float],
    abdominal: Sequence[float],
    *,
    sampling_rate_hz: float,
    ribcage_weight: float = 0.5,
    abdomen_weight: float = 0.5,
) -> DualRipAnalysis:
    """Compute Konno–Mead thoracoabdominal phase angle and weighted RIP displacement sum.

    Uses the analytic Hilbert transform on demeaned thoracic and abdominal RIP
    waveforms (trimming 10 % boundary transients when ``len >= 20``) to recover
    phase shifts within ``±2°`` across physiological breathing bands.

    Parameters
    ----------
    thoracic : Sequence[float]
        Ribcage respiratory inductance waveform (length ``>= 8``) in caller units.
    abdominal : Sequence[float]
        Abdominal respiratory inductance waveform matching ``thoracic`` length
        and unit scaling.
    sampling_rate_hz : float
        Positive finite sampling frequency in hertz.
    ribcage_weight : float
        Positive Konno–Mead ribcage weighting coefficient (default ``0.5``;
        uncalibrated unless derived from QDC or isovolume calibration).
    abdomen_weight : float
        Positive Konno–Mead abdominal weighting coefficient (default ``0.5``;
        uncalibrated unless derived from QDC or isovolume calibration).

    Returns
    -------
    DualRipAnalysis
        Phase angle, asynchrony index, paradox ratio, breathing rate, and
        demeaned weighted RIP sum in input waveform units.

    Raises
    ------
    ValueError
        When inputs differ in length, have fewer than 8 samples, contain non-finite
        values, have non-positive rate/weights, or have zero variance.
    """
    if len(thoracic) < 8 or len(thoracic) != len(abdominal):
        raise ValueError("thoracic and abdominal RIP series must have equal length >= 8.")
    if not math.isfinite(sampling_rate_hz) or sampling_rate_hz <= 0.0:
        raise ValueError("sampling_rate_hz must be positive and finite.")
    if (
        not math.isfinite(ribcage_weight)
        or ribcage_weight <= 0.0
        or not math.isfinite(abdomen_weight)
        or abdomen_weight <= 0.0
    ):
        raise ValueError("ribcage_weight and abdomen_weight must be positive and finite.")

    t_arr = np.asarray(thoracic, dtype=np.float64)
    a_arr = np.asarray(abdominal, dtype=np.float64)
    if not (np.all(np.isfinite(t_arr)) and np.all(np.isfinite(a_arr))):
        raise ValueError("RIP waveform samples must be finite numbers.")

    t_zero = t_arr - float(np.mean(t_arr))
    a_zero = a_arr - float(np.mean(a_arr))
    if float(np.std(t_zero)) <= 1e-12 or float(np.std(a_zero)) <= 1e-12:
        raise ValueError("Both thoracic and abdominal RIP channels must exhibit non-zero variance.")

    z_t = np.asarray(hilbert(t_zero), dtype=np.complex128)
    z_a = np.asarray(hilbert(a_zero), dtype=np.complex128)
    n = len(t_zero)
    trim = n // 10 if n >= 20 else 0
    sl = slice(trim, n - trim) if trim > 0 else slice(None)
    cross = complex(np.sum(z_t[sl] * np.conj(z_a[sl])))
    signed_deg = float(math.degrees(math.atan2(cross.imag, cross.real)))
    phase_deg = abs(signed_deg)

    dt = np.diff(t_zero)
    da = np.diff(a_zero)
    paradox_ratio = float(np.mean((dt * da) < 0.0))

    weighted_sum = ribcage_weight * t_zero + abdomen_weight * a_zero
    freqs = np.fft.rfftfreq(n, d=1.0 / sampling_rate_hz)
    mag = np.abs(np.fft.rfft(weighted_sum))
    band_mask = (freqs >= 0.05) & (freqs <= 1.5)
    if np.any(band_mask):
        band_freqs = freqs[band_mask]
        band_mag = mag[band_mask]
        peak_hz = float(band_freqs[int(np.argmax(band_mag))])
        breathing_rate_bpm = peak_hz * 60.0
    else:
        breathing_rate_bpm = 0.0

    return DualRipAnalysis(
        phase_angle_deg=phase_deg,
        signed_phase_deg=signed_deg,
        thoracoabdominal_asynchrony_index=phase_deg / 180.0,
        paradox_ratio=paradox_ratio,
        breathing_rate_bpm=breathing_rate_bpm,
        weighted_rip_sum=tuple(float(v) for v in weighted_sum),
    )
