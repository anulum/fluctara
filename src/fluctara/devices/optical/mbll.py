# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Modified Beer–Lambert Law (MBLL) and Short-Separation Regression
"""Deterministic Modified Beer–Lambert Law (MBLL) solver and scalp regression for fNIRS.

References
----------
- Scott Prahl, *Tabulated Molar Extinction Coefficient for Hemoglobin in Water*,
  Oregon Medical Laser Center (``https://omlc.org/spectra/hemoglobin/summary.html``,
  compiled from W. B. Gratzer and N. Kollias, 1998/1999; retrieved 2026-12-06),
  base-10 molar extinction coefficients in ``cm^-1 M^-1`` on a 2 nm grid.
- Felix Scholkmann and Martin Wolf, *General equation for the differential
  pathlength factor of the frontal human head depending on wavelength and age*,
  Journal of Biomedical Optics 18(10), 105004 (2013), Equation (6) and Table 2.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from fluctara.devices.optical.prahl_hemoglobin_1999 import (
    EXTINCTION_COEFFICIENTS_CM_INV_M_INV,
    MAX_WAVELENGTH_NM,
    MIN_WAVELENGTH_NM,
    PRAHL_1999_650_950_SHA256,
    PRAHL_1999_RETRIEVED_DATE,
    PRAHL_1999_SOURCE_URL,
)

SHORT_SEPARATION_MAX_MM = 15.0
"""Maximum source–detector separation (mm) classified as a superficial scalp channel."""

_SORTED_WAVELENGTHS: tuple[float, ...] = tuple(sorted(EXTINCTION_COEFFICIENTS_CM_INV_M_INV))

__all__ = [
    "EXTINCTION_COEFFICIENTS_CM_INV_M_INV",
    "MAX_WAVELENGTH_NM",
    "MIN_WAVELENGTH_NM",
    "PRAHL_1999_650_950_SHA256",
    "PRAHL_1999_RETRIEVED_DATE",
    "PRAHL_1999_SOURCE_URL",
    "SHORT_SEPARATION_MAX_MM",
    "MbllResult",
    "compute_mbll",
    "differential_pathlength_factor",
    "extinction_coefficients",
    "regress_short_separation",
]


@dataclass(frozen=True)
class MbllResult:
    """Haemodynamic concentration changes computed by the Modified Beer–Lambert Law.

    Attributes
    ----------
    hbo2_umol_l : tuple[float, ...]
        Oxyhaemoglobin concentration change ``Δ[HbO2]`` in ``µmol/L``.
    hbr_umol_l : tuple[float, ...]
        Deoxyhaemoglobin concentration change ``Δ[HbR]`` in ``µmol/L``.
    hbt_umol_l : tuple[float, ...]
        Total haemoglobin concentration change ``Δ[HbT] = Δ[HbO2] + Δ[HbR]`` in ``µmol/L``.
    delta_od : tuple[tuple[float, ...], ...]
        Base-10 optical density change ``ΔOD(t, λ) = −log10(I / I0)`` per sample and wavelength.
    wavelengths_nm : tuple[float, ...]
        Wavelengths in nanometres used for the inversion.
    dpf_per_wavelength : tuple[float, ...]
        Differential pathlength factors applied at each wavelength.
    separation_mm : float
        Source–detector optode separation in millimetres.
    """

    hbo2_umol_l: tuple[float, ...]
    hbr_umol_l: tuple[float, ...]
    hbt_umol_l: tuple[float, ...]
    delta_od: tuple[tuple[float, ...], ...]
    wavelengths_nm: tuple[float, ...]
    dpf_per_wavelength: tuple[float, ...]
    separation_mm: float


def extinction_coefficients(wavelength_nm: float) -> tuple[float, float]:
    """Return ``(eps_HbO2, eps_HbR)`` in ``cm^-1 M^-1`` at ``wavelength_nm``.

    Performs exact lookup on Prahl's (1999) 2 nm tabulated wavelengths and
    deterministic linear interpolation strictly between adjacent tabulated rows
    inside ``[650, 950] nm``.

    Parameters
    ----------
    wavelength_nm : float
        Optical wavelength in nanometres.

    Returns
    -------
    tuple[float, float]
        ``(eps_HbO2, eps_HbR)`` base-10 molar extinction coefficients.

    Raises
    ------
    ValueError
        When ``wavelength_nm`` is non-finite or outside ``[650, 950] nm``.
    """
    if not math.isfinite(wavelength_nm) or not (
        MIN_WAVELENGTH_NM <= wavelength_nm <= MAX_WAVELENGTH_NM
    ):
        raise ValueError(
            f"wavelength_nm must be finite and in [{MIN_WAVELENGTH_NM}, {MAX_WAVELENGTH_NM}] nm."
        )
    direct = EXTINCTION_COEFFICIENTS_CM_INV_M_INV.get(wavelength_nm)
    if direct is not None:
        return direct
    idx = bisect_right(_SORTED_WAVELENGTHS, wavelength_nm)
    lo = _SORTED_WAVELENGTHS[idx - 1]
    hi = _SORTED_WAVELENGTHS[idx]
    frac = (wavelength_nm - lo) / (hi - lo)
    o_lo, r_lo = EXTINCTION_COEFFICIENTS_CM_INV_M_INV[lo]
    o_hi, r_hi = EXTINCTION_COEFFICIENTS_CM_INV_M_INV[hi]
    return (o_lo + frac * (o_hi - o_lo), r_lo + frac * (r_hi - r_lo))


def differential_pathlength_factor(wavelength_nm: float, *, age_years: float = 30.0) -> float:
    """Compute the frontal-head Differential Pathlength Factor (Scholkmann & Wolf, 2013).

    Implements Equation (6) and Table 2 of Scholkmann & Wolf (2013):
    ``DPF(λ, A) = α + β * A^γ + δ * λ^3 + ε * λ^2 + ζ * λ`` with
    ``α = 223.3``, ``β = 0.05624``, ``γ = 0.8493``, ``δ = −5.723e-7``,
    ``ε = 0.001245``, and ``ζ = −0.9025``.

    Parameters
    ----------
    wavelength_nm : float
        Optical wavelength in nanometres inside ``[650, 950] nm``.
    age_years : float
        Participant age in years inside ``[1.0, 100.0]`` (default ``30.0``).

    Returns
    -------
    float
        Dimensionless Differential Pathlength Factor ``DPF(λ, age)``.

    Raises
    ------
    ValueError
        When ``wavelength_nm`` or ``age_years`` is outside its validated domain.
    """
    if not math.isfinite(wavelength_nm) or not (
        MIN_WAVELENGTH_NM <= wavelength_nm <= MAX_WAVELENGTH_NM
    ):
        raise ValueError(
            f"wavelength_nm must be finite and in [{MIN_WAVELENGTH_NM}, {MAX_WAVELENGTH_NM}] nm."
        )
    if not math.isfinite(age_years) or not (1.0 <= age_years <= 100.0):
        raise ValueError("age_years must be finite and within [1.0, 100.0].")
    alpha = 223.3
    beta = 0.05624
    gamma = 0.8493
    delta = -5.723e-7
    epsilon = 0.001245
    zeta = -0.9025
    wl = wavelength_nm
    return float(
        alpha + beta * (age_years**gamma) + delta * (wl**3) + epsilon * (wl**2) + zeta * wl
    )


def compute_mbll(
    wavelengths_nm: Sequence[float],
    intensities: Sequence[Sequence[float]],
    *,
    separation_mm: float = 30.0,
    baseline_intensities: Sequence[float] | None = None,
    dpf_per_wavelength: Sequence[float] | None = None,
    age_years: float = 30.0,
) -> MbllResult:
    """Solve the Modified Beer–Lambert Law for ``Δ[HbO2]``, ``Δ[HbR]``, and ``Δ[HbT]``.

    Parameters
    ----------
    wavelengths_nm : Sequence[float]
        At least two distinct optical wavelengths in ``[650, 950] nm``.
    intensities : Sequence[Sequence[float]]
        Sample-major positive optical intensities ``[sample][wavelength]``.
    separation_mm : float
        Source–detector separation in millimetres (must be positive and finite).
    baseline_intensities : Sequence[float] | None
        Optional reference baseline intensity ``I0`` per wavelength. When ``None``,
        uses the arithmetic mean of ``intensities`` per wavelength.
    dpf_per_wavelength : Sequence[float] | None
        Optional explicit positive Differential Pathlength Factors. When ``None``,
        computed with :func:`differential_pathlength_factor` at ``age_years``.
    age_years : float
        Participant age in years used when ``dpf_per_wavelength`` is ``None``.

    Returns
    -------
    MbllResult
        Concentration changes in ``µmol/L`` alongside optical density deltas.

    Raises
    ------
    ValueError
        When wavelengths are collinear/too few, intensities are empty/ragged/non-positive,
        or separation/DPF inputs are invalid.
    """
    wl_tuple = tuple(float(w) for w in wavelengths_nm)
    if len(wl_tuple) < 2:
        raise ValueError("At least two wavelengths are required for MBLL inversion.")
    if not math.isfinite(separation_mm) or separation_mm <= 0.0:
        raise ValueError("separation_mm must be positive and finite.")
    if not intensities:
        raise ValueError("intensities must contain at least one sample.")

    n_wl = len(wl_tuple)
    rows: list[list[float]] = []
    for row in intensities:
        if len(row) != n_wl:
            raise ValueError("Every intensity sample must match the wavelength count.")
        parsed = [float(val) for val in row]
        if any(not math.isfinite(v) or v <= 0.0 for v in parsed):
            raise ValueError("All optical intensities must be strictly positive finite numbers.")
        rows.append(parsed)

    if baseline_intensities is None:
        base_vec = [sum(r[j] for r in rows) / len(rows) for j in range(n_wl)]
    else:
        if len(baseline_intensities) != n_wl:
            raise ValueError("baseline_intensities must match the wavelength count.")
        base_vec = [float(val) for val in baseline_intensities]
        if any(not math.isfinite(v) or v <= 0.0 for v in base_vec):
            raise ValueError("baseline_intensities must be strictly positive finite numbers.")

    if dpf_per_wavelength is None:
        dpf_tuple = tuple(
            differential_pathlength_factor(wl, age_years=age_years) for wl in wl_tuple
        )
    else:
        if len(dpf_per_wavelength) != n_wl:
            raise ValueError("dpf_per_wavelength must match the wavelength count.")
        dpf_tuple = tuple(float(d) for d in dpf_per_wavelength)
        if any(not math.isfinite(d) or d <= 0.0 for d in dpf_tuple):
            raise ValueError("dpf_per_wavelength values must be positive and finite.")

    d_cm = separation_mm / 10.0
    design = np.empty((n_wl, 2), dtype=np.float64)
    for j, (wl, dpf) in enumerate(zip(wl_tuple, dpf_tuple, strict=True)):
        eps_o, eps_r = extinction_coefficients(wl)
        path_cm = d_cm * dpf
        design[j, 0] = eps_o * path_cm
        design[j, 1] = eps_r * path_cm

    gram = design.T @ design
    det = float(gram[0, 0] * gram[1, 1] - gram[0, 1] * gram[1, 0])
    scale = float(gram[0, 0] * gram[1, 1])
    if abs(det) <= 1e-10 * scale:
        raise ValueError("Wavelength extinction matrix is singular; supply distinct wavelengths.")

    inv_gram = (
        np.array(
            [[gram[1, 1], -gram[0, 1]], [-gram[1, 0], gram[0, 0]]],
            dtype=np.float64,
        )
        / det
    )
    pinv = inv_gram @ design.T

    delta_od_rows: list[tuple[float, ...]] = []
    hbo2_out: list[float] = []
    hbr_out: list[float] = []
    hbt_out: list[float] = []
    for sample in rows:
        dod = np.array(
            [-math.log10(val / base) for val, base in zip(sample, base_vec, strict=True)],
            dtype=np.float64,
        )
        conc_mol_l = pinv @ dod
        o_umol = float(conc_mol_l[0] * 1e6)
        r_umol = float(conc_mol_l[1] * 1e6)
        delta_od_rows.append(tuple(float(v) for v in dod))
        hbo2_out.append(o_umol)
        hbr_out.append(r_umol)
        hbt_out.append(o_umol + r_umol)

    return MbllResult(
        hbo2_umol_l=tuple(hbo2_out),
        hbr_umol_l=tuple(hbr_out),
        hbt_umol_l=tuple(hbt_out),
        delta_od=tuple(delta_od_rows),
        wavelengths_nm=wl_tuple,
        dpf_per_wavelength=dpf_tuple,
        separation_mm=separation_mm,
    )


def regress_short_separation(
    long_channel: Sequence[float],
    short_channels: Sequence[Sequence[float]],
    *,
    short_separations_mm: Sequence[float] | None = None,
) -> tuple[float, ...]:
    """Remove superficial scalp haemodynamic interference via OLS short-channel regression.

    Centers each short-separation regressor before least-squares projection so
    the long channel's baseline offset is preserved while correlated superficial
    pulsatility and systemic Mayer-wave drift are cancelled.

    Parameters
    ----------
    long_channel : Sequence[float]
        Long-separation cortical concentration series (length ``N >= 2``).
    short_channels : Sequence[Sequence[float]]
        One or more short-separation reference series, each of length ``N``.
    short_separations_mm : Sequence[float] | None
        Optional optode separations in mm; when supplied, every channel must be
        strictly positive and ``<= SHORT_SEPARATION_MAX_MM`` (15.0 mm).

    Returns
    -------
    tuple[float, ...]
        Superficial-regressed cortical concentration series of length ``N``.

    Raises
    ------
    ValueError
        When series lengths mismatch, fewer than two samples are given, any value
        is non-finite, or a declared short separation exceeds 15.0 mm.
    """
    if len(long_channel) < 2:
        raise ValueError("long_channel must contain at least two samples.")
    if not short_channels:
        raise ValueError("At least one short-separation reference channel is required.")
    if short_separations_mm is not None:
        if len(short_separations_mm) != len(short_channels):
            raise ValueError("short_separations_mm must match the number of short channels.")
        for sep in short_separations_mm:
            if not math.isfinite(sep) or sep <= 0.0 or sep > SHORT_SEPARATION_MAX_MM:
                raise ValueError(
                    f"Short-separation channels must be within (0, {SHORT_SEPARATION_MAX_MM}] mm."
                )

    y = np.asarray(long_channel, dtype=np.float64)
    if not np.all(np.isfinite(y)):
        raise ValueError("long_channel values must be finite.")

    n_samples = len(y)
    cols: list[np.ndarray] = []
    for ch in short_channels:
        if len(ch) != n_samples:
            raise ValueError("Every short-separation channel must match long_channel length.")
        arr = np.asarray(ch, dtype=np.float64)
        if not np.all(np.isfinite(arr)):
            raise ValueError("Short-separation channel values must be finite.")
        cols.append(arr - float(np.mean(arr)))

    x_mat = np.column_stack(cols)
    y_centered = y - float(np.mean(y))
    beta, _, _, _ = np.linalg.lstsq(x_mat, y_centered, rcond=None)
    cleaned = y - (x_mat @ beta)
    return tuple(float(v) for v in cleaned)
