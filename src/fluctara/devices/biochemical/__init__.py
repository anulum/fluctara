# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Epigastric EGG & Sweat Microfluidics Sensorics
"""Epigastric 0.05 Hz EGG slow-wave analysis and sweat microfluidic biosensor contracts."""

from __future__ import annotations

from fluctara.devices.biochemical.egg import (
    BRADYGASTRIA_MIN_CPM,
    EGG_DEVICE_PROFILE,
    MIN_EGG_DURATION_S,
    NORMOGASTRIA_MAX_CPM,
    NORMOGASTRIA_MIN_CPM,
    TACHYGASTRIA_MAX_CPM,
    EggAnalysisResult,
    EggDeviceProfile,
    analyse_egg,
)
from fluctara.devices.biochemical.sweat import (
    HIGH_SODIUM_LOSS_MG,
    HIGH_SODIUM_SWEAT_MMOL_L,
    MODERATE_FLUID_LOSS_ML,
    SWEAT_DEVICE_PROFILES,
    SweatAnalysisResult,
    SweatDeviceProfile,
    evaluate_sweat_microfluidics,
)

__all__ = [
    "BRADYGASTRIA_MIN_CPM",
    "EGG_DEVICE_PROFILE",
    "HIGH_SODIUM_LOSS_MG",
    "HIGH_SODIUM_SWEAT_MMOL_L",
    "MIN_EGG_DURATION_S",
    "MODERATE_FLUID_LOSS_ML",
    "NORMOGASTRIA_MAX_CPM",
    "NORMOGASTRIA_MIN_CPM",
    "SWEAT_DEVICE_PROFILES",
    "TACHYGASTRIA_MAX_CPM",
    "EggAnalysisResult",
    "EggDeviceProfile",
    "SweatAnalysisResult",
    "SweatDeviceProfile",
    "analyse_egg",
    "evaluate_sweat_microfluidics",
]
