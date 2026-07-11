# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Feature Availability Status Aliases (Batch A)
"""Standalone-compatible feature-availability status alias routes.

These short alias routes map to the existing FLUCTARA compat services so
the standalone client can probe per-feature availability without depending
on the larger compat router contracts. The route paths retain their
published ``/api/v3/...`` epoch labels; the module name describes the
routed capability.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

router = APIRouter(tags=["phase-status"])


def _phase_payload(phase: int, name: str, features: list[str]) -> dict[str, Any]:
    return {
        "available": True,
        "phase": phase,
        "name": name,
        "features": features,
    }


@router.get("/api/v3/status")
def global_status() -> dict[str, Any]:
    return {
        "service": "fluctara",
        "available": True,
        "version": "v3",
    }


@router.get("/api/v3/phases-36-40/status")
def phases_36_40_status() -> dict[str, Any]:
    return {
        "phase_36_clinical_protocols": _phase_payload(
            36,
            "Clinical Protocols",
            ["40Hz Gamma", "Vagus Nerve", "HRV Coherence", "Tinnitus"],
        ),
        "phase_37_ai_voice": _phase_payload(
            37,
            "AI & Voice",
            ["Voice Biomarkers", "Generative Soundscapes", "Digital Twin"],
        ),
        "phase_38_immersive": _phase_payload(
            38,
            "Immersive Experience",
            ["Spatial Audio", "Coloured Noise", "ASMR", "Journeys"],
        ),
        "phase_39_advanced_sleep": _phase_payload(
            39,
            "Advanced Sleep",
            ["Sleep Debt", "Lucid Dream", "Circadian", "Dream Recall"],
        ),
        "phase_40_clinical_expansion": _phase_payload(
            40,
            "Clinical Expansion",
            ["Pain Management", "Migraine", "Stroke Recovery"],
        ),
    }


@router.get("/api/v3/phase6a/status")
def phase6a_status() -> dict[str, Any]:
    return _phase_payload(
        6,
        "EEG Integration",
        ["EEG Capture", "Band Power", "Peak Frequency", "Effectiveness"],
    )


@router.get("/api/v3/phase6b/status")
def phase6b_status() -> dict[str, Any]:
    return _phase_payload(
        6,
        "CGM Integration",
        ["Glucose Streaming", "Trend Detection", "Adaptive Protocols"],
    )


@router.get("/api/v3/phase6c/status")
def phase6c_status() -> dict[str, Any]:
    return _phase_payload(
        6,
        "Spatial Audio",
        ["HRTF Positioning", "Room Acoustics", "Bone Conduction"],
    )


@router.get("/api/v3/phase6d/status")
def phase6d_status() -> dict[str, Any]:
    return _phase_payload(
        6,
        "Natural Language",
        ["Intent Parser", "Context-Aware Commands", "Voice Control"],
    )


@router.get("/api/v3/phase13/status")
def phase13_status() -> dict[str, Any]:
    return _phase_payload(
        13,
        "Wearable Integration",
        ["Garmin", "Whoop", "Apple Watch", "FocusCalm", "Apollo Neuro"],
    )
