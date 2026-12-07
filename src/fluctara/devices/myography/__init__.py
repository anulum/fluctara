# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Myography, Full-Body IMU & Plantar Baropodometry
"""Surface sEMG, advisory jaw-clench flag, Movella DOT 9-DoF IMU, and plantar baropodometry."""

from __future__ import annotations

from fluctara.devices.myography.baropodometry import (
    BAROPODOMETRY_DEVICE_PROFILES,
    CHI2_2DOF_95,
    BaropodometryDeviceProfile,
    BaropodometrySummary,
    analyse_baropodometry,
)
from fluctara.devices.myography.movella_dot import (
    MAX_MOVELLA_PAYLOAD_BYTES,
    MIN_MOVELLA_PAYLOAD_BYTES,
    MOVELLA_DOT_PROFILE,
    MOVELLA_MEASUREMENT_SERVICE_UUID,
    MOVELLA_MEDIUM_PAYLOAD_CHAR_UUID,
    MovellaDotProfile,
    MovellaDotSample,
    parse_movella_dot_payload,
)
from fluctara.devices.myography.semg_processor import (
    DEFAULT_JAW_CLENCH_HF_RATIO,
    DEFAULT_JAW_CLENCH_RMS_UV,
    MAX_SEMG_RATE_HZ,
    MIN_SEMG_RATE_HZ,
    SEMG_DEVICE_PROFILES,
    SemgAnalysisResult,
    SemgDeviceProfile,
    analyse_semg,
)

__all__ = [
    "BAROPODOMETRY_DEVICE_PROFILES",
    "CHI2_2DOF_95",
    "DEFAULT_JAW_CLENCH_HF_RATIO",
    "DEFAULT_JAW_CLENCH_RMS_UV",
    "MAX_MOVELLA_PAYLOAD_BYTES",
    "MAX_SEMG_RATE_HZ",
    "MIN_MOVELLA_PAYLOAD_BYTES",
    "MIN_SEMG_RATE_HZ",
    "MOVELLA_DOT_PROFILE",
    "MOVELLA_MEASUREMENT_SERVICE_UUID",
    "MOVELLA_MEDIUM_PAYLOAD_CHAR_UUID",
    "SEMG_DEVICE_PROFILES",
    "BaropodometryDeviceProfile",
    "BaropodometrySummary",
    "MovellaDotProfile",
    "MovellaDotSample",
    "SemgAnalysisResult",
    "SemgDeviceProfile",
    "analyse_baropodometry",
    "analyse_semg",
    "parse_movella_dot_payload",
]
