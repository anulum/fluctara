# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Software Safety Chaos & Metrology Harness
"""Deterministic fault-injection chaos drills and replay timing qualification harness."""

from __future__ import annotations

from tools.hil_metrology.chaos_harness import (
    CHAOS_REPORT_SCHEMA_V1,
    ChaosDrillResult,
    SafetyChaosReport,
    drill_audio_route_hot_swap,
    drill_brainflow_synthetic_drop,
    drill_lsl_stream_drop,
    drill_replay_timing_qualification,
    drill_sab_ring_overflow_and_quality_latch,
    drill_safety_supervisor_immediate_optical_cutoff,
    main,
    run_safety_chaos_suite,
)

__all__ = [
    "CHAOS_REPORT_SCHEMA_V1",
    "ChaosDrillResult",
    "SafetyChaosReport",
    "drill_audio_route_hot_swap",
    "drill_brainflow_synthetic_drop",
    "drill_lsl_stream_drop",
    "drill_replay_timing_qualification",
    "drill_sab_ring_overflow_and_quality_latch",
    "drill_safety_supervisor_immediate_optical_cutoff",
    "main",
    "run_safety_chaos_suite",
]
