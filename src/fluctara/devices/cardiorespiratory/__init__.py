# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cardiorespiratory Sensorics
"""Dual-band RIP, nasal capnography cadence guard, sternal SCG/PAT/PTT, and local JSON BCG."""

from __future__ import annotations

from fluctara.devices.cardiorespiratory.capnography import (
    CAPNOGRAPHY_DEVICE_PROFILES,
    DEFAULT_HYPOCAPNIA_MAX_BPM,
    HYPOCAPNIA_ETCO2_THRESHOLD_MMHG,
    MIN_SAFE_PACING_BPM,
    CapnographyDeviceProfile,
    CapnographySummary,
    HypocapniaGuardDecision,
    analyse_capnogram,
    evaluate_hypocapnia_guard,
)
from fluctara.devices.cardiorespiratory.dual_rip import (
    RIP_DEVICE_PROFILES,
    DualRipAnalysis,
    RipDeviceProfile,
    analyse_dual_rip,
)
from fluctara.devices.cardiorespiratory.local_bcg import (
    BCG_DEVICE_PROFILES,
    MAX_LOCAL_BCG_RESPONSE_BYTES,
    BcgDeviceProfile,
    LocalBcgFrame,
    fetch_local_bcg_snapshot,
    parse_local_bcg_payload,
    validate_local_bcg_url,
)
from fluctara.devices.cardiorespiratory.scg_ptt import (
    MAX_PAT_MS,
    MAX_PTT_MS,
    MAX_R_AO_MS,
    MIN_PAT_MS,
    MIN_PTT_MS,
    MIN_R_AO_MS,
    PatResult,
    ScgRAoResult,
    TruePttResult,
    extract_pulse_arrival_time,
    extract_scg_ppg_pulse_transit_time,
    extract_scg_r_ao_interval,
)

__all__ = [
    "BCG_DEVICE_PROFILES",
    "CAPNOGRAPHY_DEVICE_PROFILES",
    "DEFAULT_HYPOCAPNIA_MAX_BPM",
    "HYPOCAPNIA_ETCO2_THRESHOLD_MMHG",
    "MAX_LOCAL_BCG_RESPONSE_BYTES",
    "MAX_PAT_MS",
    "MAX_PTT_MS",
    "MAX_R_AO_MS",
    "MIN_PAT_MS",
    "MIN_PTT_MS",
    "MIN_R_AO_MS",
    "MIN_SAFE_PACING_BPM",
    "RIP_DEVICE_PROFILES",
    "BcgDeviceProfile",
    "CapnographyDeviceProfile",
    "CapnographySummary",
    "DualRipAnalysis",
    "HypocapniaGuardDecision",
    "LocalBcgFrame",
    "PatResult",
    "RipDeviceProfile",
    "ScgRAoResult",
    "TruePttResult",
    "analyse_capnogram",
    "analyse_dual_rip",
    "evaluate_hypocapnia_guard",
    "extract_pulse_arrival_time",
    "extract_scg_ppg_pulse_transit_time",
    "extract_scg_r_ao_interval",
    "fetch_local_bcg_snapshot",
    "parse_local_bcg_payload",
    "validate_local_bcg_url",
]
