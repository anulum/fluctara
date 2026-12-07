# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Plantar Baropodometry Centre-of-Pressure (CoP) & 95 % Sway Ellipse
"""Plantar pressure insole Centre-of-Pressure (CoP) sway path and 95 % ellipse analysis.

Computes mediolateral (``ML``) and anteroposterior (``AP``) Centre-of-Pressure
trajectories, total Euclidean sway path length, mean sway velocity, and the
exact ``χ²(2, 0.95)`` 95 % confidence prediction ellipse area across
caller-supplied pressure-insole force matrices.

No direct pressure-insole hardware transport driver is integrated yet; all
baropodometry device reference profiles therefore carry
``qualification_status="NOT_INTEGRATED"``.

References
----------
- T. E. Prieto, J. B. Myklebust, R. G. Hoffmann, E. G. Lovett, and B. M.
  Myklebust, *Measures of postural steadiness: differences between healthy
  young and elderly adults*, IEEE Transactions on Biomedical Engineering
  43(9):956–966 (1996) (Centre-of-Pressure sway path length, mean velocity,
  and 95 % confidence prediction ellipse area).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

CHI2_2DOF_95 = 5.991464547107979
"""Exact chi-square 95 % quantile for 2 degrees of freedom (``−2 ln 0.05``)."""


@dataclass(frozen=True)
class BaropodometryDeviceProfile:
    """Reference descriptor for one plantar pressure insole family."""

    profile_id: str
    display_name: str
    nominal_rate_hz: float
    transport: str
    qualification_status: str = "NOT_INTEGRATED"


BAROPODOMETRY_DEVICE_PROFILES: tuple[BaropodometryDeviceProfile, ...] = (
    BaropodometryDeviceProfile(
        profile_id="moticon_opengo",
        display_name="Moticon OpenGO Sensor Insole",
        nominal_rate_hz=100.0,
        transport="caller_supplied_frames_only",
    ),
    BaropodometryDeviceProfile(
        profile_id="xsensor_x4_insole",
        display_name="XSENSOR X4 Intelligent Insole",
        nominal_rate_hz=150.0,
        transport="caller_supplied_frames_only",
    ),
)
"""Plantar baropodometry hardware reference profiles (caller-supplied force frames only)."""


@dataclass(frozen=True)
class BaropodometrySummary:
    """Centre-of-Pressure (CoP) postural sway trajectory and 95 % ellipse metrics.

    Attributes
    ----------
    cop_ml_mm : tuple[float, ...]
        Mediolateral Centre-of-Pressure coordinate per loaded frame in millimetres.
    cop_ap_mm : tuple[float, ...]
        Anteroposterior Centre-of-Pressure coordinate per loaded frame in millimetres.
    mean_cop_ml_mm : float
        Mean mediolateral Centre-of-Pressure position in millimetres.
    mean_cop_ap_mm : float
        Mean anteroposterior Centre-of-Pressure position in millimetres.
    sway_path_length_mm : float
        Total Euclidean CoP sway path length across loaded frames in millimetres.
    mean_sway_velocity_mm_s : float
        Mean CoP sway speed in millimetres per second.
    confidence_ellipse_area_mm2 : float
        Exact 95 % confidence prediction ellipse area in square millimetres.
    peak_total_force_n : float
        Peak summed plantar vertical force across all frames in newtons.
    """

    cop_ml_mm: tuple[float, ...]
    cop_ap_mm: tuple[float, ...]
    mean_cop_ml_mm: float
    mean_cop_ap_mm: float
    sway_path_length_mm: float
    mean_sway_velocity_mm_s: float
    confidence_ellipse_area_mm2: float
    peak_total_force_n: float


def analyse_baropodometry(
    sensor_coords_mm: Sequence[tuple[float, float]],
    force_frames_n: Sequence[Sequence[float]],
    *,
    sampling_rate_hz: float,
    min_total_force_n: float = 10.0,
) -> BaropodometrySummary:
    """Compute plantar Centre-of-Pressure trajectory, sway velocity, and 95 % ellipse area.

    Parameters
    ----------
    sensor_coords_mm : Sequence[tuple[float, float]]
        At least 3 finite ``(ml_mm, ap_mm)`` plantar sensor coordinates in millimetres.
    force_frames_n : Sequence[Sequence[float]]
        At least 4 force frames (newtons, non-negative) matching sensor count.
    sampling_rate_hz : float
        Positive finite frame sampling frequency in hertz.
    min_total_force_n : float
        Positive minimum total plantar load (newtons) for a frame to be loaded.

    Returns
    -------
    BaropodometrySummary
        CoP coordinates, sway path length, mean velocity, 95 % ellipse area, and peak load.

    Raises
    ------
    ValueError
        When geometry, forces, sampling rate, or loaded frame counts are invalid.
    """
    n_sensors = len(sensor_coords_mm)
    if n_sensors < 3:
        raise ValueError("At least 3 plantar sensor coordinates are required.")
    if len(force_frames_n) < 4:
        raise ValueError("At least 4 plantar force frames are required.")
    if not math.isfinite(sampling_rate_hz) or sampling_rate_hz <= 0.0:
        raise ValueError("sampling_rate_hz must be positive and finite.")
    if not math.isfinite(min_total_force_n) or min_total_force_n <= 0.0:
        raise ValueError("min_total_force_n must be positive and finite.")

    coords = np.asarray(sensor_coords_mm, dtype=np.float64)
    if coords.ndim != 2 or coords.shape[1] != 2 or not np.all(np.isfinite(coords)):
        raise ValueError("sensor_coords_mm must contain finite (ml_mm, ap_mm) pairs.")

    ml_coords = coords[:, 0]
    ap_coords = coords[:, 1]
    cop_ml: list[float] = []
    cop_ap: list[float] = []
    peak_force = 0.0

    for frame in force_frames_n:
        if len(frame) != n_sensors:
            raise ValueError("Each plantar force frame must match the sensor coordinate count.")
        f_arr = np.asarray(frame, dtype=np.float64)
        if not np.all(np.isfinite(f_arr)) or float(np.min(f_arr)) < 0.0:
            raise ValueError("Plantar force samples must be finite and non-negative.")
        total = float(np.sum(f_arr))
        peak_force = max(peak_force, total)
        if total >= min_total_force_n:
            cop_ml.append(float(np.dot(f_arr, ml_coords) / total))
            cop_ap.append(float(np.dot(f_arr, ap_coords) / total))

    if len(cop_ml) < 4:
        raise ValueError("At least 4 loaded frames above min_total_force_n are required.")

    ml_arr = np.asarray(cop_ml, dtype=np.float64)
    ap_arr = np.asarray(cop_ap, dtype=np.float64)
    dx = np.diff(ml_arr)
    dy = np.diff(ap_arr)
    sway_path = float(np.sum(np.hypot(dx, dy)))
    duration_s = (len(ml_arr) - 1) / sampling_rate_hz
    mean_vel = sway_path / duration_s

    cov = np.cov(ml_arr, ap_arr, ddof=1)
    det = float(cov[0, 0] * cov[1, 1] - cov[0, 1] * cov[1, 0])
    ellipse_area = math.pi * CHI2_2DOF_95 * math.sqrt(max(0.0, det))

    return BaropodometrySummary(
        cop_ml_mm=tuple(cop_ml),
        cop_ap_mm=tuple(cop_ap),
        mean_cop_ml_mm=float(np.mean(ml_arr)),
        mean_cop_ap_mm=float(np.mean(ap_arr)),
        sway_path_length_mm=sway_path,
        mean_sway_velocity_mm_s=mean_vel,
        confidence_ellipse_area_mm2=ellipse_area,
        peak_total_force_n=peak_force,
    )
