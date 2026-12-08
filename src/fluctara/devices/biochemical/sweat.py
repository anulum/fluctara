# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sweat Microfluidics Hydration & Electrolyte Biosensor Contract
"""Microfluidic sweat-rate and sodium/potassium electrolyte hydration analysis.

Notes
-----
This module validates caller-supplied scalar sweat telemetry only and implements
no BLE or hardware transport reader, so :data:`SWEAT_DEVICE_PROFILES` carry
``qualification_status="NOT_INTEGRATED"``.

References
----------
- L. B. Baker, *Sweating Rate and Sweat Sodium Concentration in Athletes: A Review
  of Methodology and Intra/Interindividual Variability*, Sports Medicine
  47(Suppl. 1):111–128 (2017), doi:10.1007/s40279-017-0691-5 (normative athlete
  sweat ``[Na+]`` upper-quartile elevated concentration ``>= 70 mmol/L`` and
  cumulative sodium replacement context ``>= 1,200 mg``).
- M. N. Sawka et al., *American College of Sports Medicine Position Stand: Exercise
  and Fluid Replacement*, Medicine & Science in Sports & Exercise 39(2):377–390
  (2007), doi:10.1249/mss.0b013e31802ca597 (fluid-loss replacement guidance around
  ~1 % body-mass sweat loss, ``~750 mL`` for a 75 kg adult).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

SODIUM_ATOMIC_MASS_MG_PER_MMOL = 22.99
"""Standard molar mass of sodium (mg/mmol; IUPAC) used for total sodium loss computation."""

HIGH_SODIUM_SWEAT_MMOL_L = 70.0
"""Elevated sweat sodium concentration threshold (mmol/L; Baker, 2017 upper normative quartile)."""

HIGH_SODIUM_LOSS_MG = 1200.0
"""Cumulative session sodium-loss advisory threshold (mg; ~52 mmol Na+, Baker, 2017)."""

MODERATE_FLUID_LOSS_ML = 750.0
"""Cumulative sweat volume threshold (mL; ~1 % body mass in a 75 kg adult, Sawka et al., 2007)."""


@dataclass(frozen=True)
class SweatDeviceProfile:
    """Reference descriptor for one microfluidic sweat biosensor patch family."""

    profile_id: str
    display_name: str
    nominal_rate_hz: float
    transport: str
    qualification_status: str = "NOT_INTEGRATED"


SWEAT_DEVICE_PROFILES: tuple[SweatDeviceProfile, ...] = (
    SweatDeviceProfile(
        profile_id="epicore_connected_hydration",
        display_name="Epicore Connected Hydration Microfluidic Patch",
        nominal_rate_hz=0.1,
        transport="caller_supplied_metrics_only",
    ),
    SweatDeviceProfile(
        profile_id="nix_hydration_biosensor",
        display_name="Nix Hydration Biosensor Patch",
        nominal_rate_hz=0.1,
        transport="caller_supplied_metrics_only",
    ),
)
"""Reference profiles for microfluidic sweat patches (caller-supplied scalar analysis only)."""


@dataclass(frozen=True)
class SweatAnalysisResult:
    """Validated sweat microfluidics telemetry and electrolyte balance state.

    Attributes
    ----------
    sweat_rate_ml_h : float
        Instantaneous sweat rate in millilitres per hour.
    sodium_mmol_l : float
        Sweat sodium concentration in millimoles per litre.
    potassium_mmol_l : float | None
        Optional sweat potassium concentration in millimoles per litre.
    fluid_loss_ml : float
        Cumulative session sweat volume loss in millilitres.
    estimated_sodium_loss_mg : float
        Estimated cumulative sodium loss in milligrams.
    electrolyte_balance_state : str
        Deterministic hydration state (``"euhydrated"``,
        ``"moderate_electrolyte_depletion"``, or ``"high_sodium_sweat_loss"``).
    """

    sweat_rate_ml_h: float
    sodium_mmol_l: float
    potassium_mmol_l: float | None
    fluid_loss_ml: float
    estimated_sodium_loss_mg: float
    electrolyte_balance_state: str


def evaluate_sweat_microfluidics(
    *,
    sweat_rate_ml_h: float,
    sodium_mmol_l: float,
    fluid_loss_ml: float,
    potassium_mmol_l: float | None = None,
) -> SweatAnalysisResult:
    """Validate microfluidic sweat metrics and compute cumulative sodium loss state.

    Parameters
    ----------
    sweat_rate_ml_h : float
        Sweat rate in ``[0.0, 4000.0] mL/h``.
    sodium_mmol_l : float
        Sweat sodium concentration in ``[5.0, 160.0] mmol/L``.
    fluid_loss_ml : float
        Cumulative fluid loss in ``[0.0, 10_000.0] mL``.
    potassium_mmol_l : float | None
        Optional sweat potassium concentration in ``[1.0, 25.0] mmol/L``.

    Returns
    -------
    SweatAnalysisResult
        Validated sweat telemetry, estimated sodium loss (mg), and hydration state.

    Raises
    ------
    ValueError
        When any metric is non-finite or outside physiological bounds.
    """
    if not math.isfinite(sweat_rate_ml_h) or not (0.0 <= sweat_rate_ml_h <= 4000.0):
        raise ValueError("sweat_rate_ml_h must be finite and within [0.0, 4000.0] mL/h.")
    if not math.isfinite(sodium_mmol_l) or not (5.0 <= sodium_mmol_l <= 160.0):
        raise ValueError("sodium_mmol_l must be finite and within [5.0, 160.0] mmol/L.")
    if not math.isfinite(fluid_loss_ml) or not (0.0 <= fluid_loss_ml <= 10_000.0):
        raise ValueError("fluid_loss_ml must be finite and within [0.0, 10000.0] mL.")
    if potassium_mmol_l is not None and (
        not math.isfinite(potassium_mmol_l) or not (1.0 <= potassium_mmol_l <= 25.0)
    ):
        raise ValueError("potassium_mmol_l must be finite and within [1.0, 25.0] mmol/L.")

    na_loss_mg = (fluid_loss_ml / 1000.0) * sodium_mmol_l * SODIUM_ATOMIC_MASS_MG_PER_MMOL
    if sodium_mmol_l >= HIGH_SODIUM_SWEAT_MMOL_L or na_loss_mg >= HIGH_SODIUM_LOSS_MG:
        state = "high_sodium_sweat_loss"
    elif fluid_loss_ml >= MODERATE_FLUID_LOSS_ML:
        state = "moderate_electrolyte_depletion"
    else:
        state = "euhydrated"

    return SweatAnalysisResult(
        sweat_rate_ml_h=sweat_rate_ml_h,
        sodium_mmol_l=sodium_mmol_l,
        potassium_mmol_l=potassium_mmol_l,
        fluid_loss_ml=fluid_loss_ml,
        estimated_sodium_loss_mg=na_loss_mg,
        electrolyte_balance_state=state,
    )
