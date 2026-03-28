# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Medical terminology: LOINC→SCPN layer mapping, ICD-10→condition profiles."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class LOINCMapping:
    loinc_code: str
    metric: str
    scpn_layer: int
    description: str


@dataclass(frozen=True)
class ICD10Mapping:
    icd10_code: str
    condition: str
    scpn_layer: int
    layer_deficit_pattern: dict[int, float]


LOINC_MAPPINGS: dict[str, LOINCMapping] = {
    "80404-7": LOINCMapping("80404-7", "hrv", 5, "Heart rate variability"),
    "8867-4": LOINCMapping("8867-4", "heart_rate", 4, "Heart rate"),
    "8310-5": LOINCMapping("8310-5", "body_temperature", 4, "Body temperature"),
    "2708-6": LOINCMapping("2708-6", "spo2", 4, "Oxygen saturation"),
    "718-7": LOINCMapping("718-7", "hemoglobin", 3, "Hemoglobin"),
    "42719-5": LOINCMapping("42719-5", "cortisol", 6, "Cortisol"),
    "14933-6": LOINCMapping("14933-6", "melatonin", 6, "Melatonin"),
    "8480-6": LOINCMapping("8480-6", "systolic_bp", 4, "Systolic blood pressure"),
    "8462-4": LOINCMapping("8462-4", "diastolic_bp", 4, "Diastolic blood pressure"),
    "9279-1": LOINCMapping("9279-1", "respiratory_rate", 4, "Respiratory rate"),
    "55284-4": LOINCMapping("55284-4", "blood_pressure", 4, "Blood pressure panel"),
    "30525-0": LOINCMapping("30525-0", "age", 0, "Age"),
}

ICD10_MAPPINGS: dict[str, ICD10Mapping] = {
    "F32": ICD10Mapping("F32", "Major depressive disorder", 2, {2: -0.3, 5: -0.4}),
    "F41": ICD10Mapping("F41", "Anxiety disorders", 5, {5: -0.5, 2: 0.2}),
    "F43.1": ICD10Mapping("F43.1", "PTSD", 9, {9: -0.6, 5: -0.3}),
    "G47": ICD10Mapping("G47", "Sleep disorders", 6, {6: -0.5, 2: -0.2}),
    "M54.5": ICD10Mapping("M54.5", "Chronic pain (low back)", 4, {4: -0.4, 5: -0.3}),
    "F90": ICD10Mapping("F90", "ADHD", 2, {2: -0.4, 5: -0.2}),
    "G44": ICD10Mapping("G44", "Tension headache", 4, {4: -0.3, 2: -0.1}),
    "G89": ICD10Mapping("G89", "Chronic pain (general)", 4, {4: -0.4, 5: -0.3}),
}

# CPT billing codes for biofeedback/neurofeedback
CPT_CODES: dict[str, dict[str, Any]] = {
    "90901": {"description": "Biofeedback training, any modality", "rate_usd": 45.0},
    "90875": {"description": "Psychophysio therapy + biofeedback, 30min", "rate_usd": 75.0},
    "90876": {"description": "Psychophysio therapy + biofeedback, 45min", "rate_usd": 95.0},
    "96158": {"description": "Health behavior intervention, initial 30min", "rate_usd": 55.0},
    "96159": {"description": "Health behavior intervention, add 15min", "rate_usd": 25.0},
    "97532": {"description": "Cognitive skills development", "rate_usd": 40.0},
}


def map_loinc(code: str) -> LOINCMapping | None:
    return LOINC_MAPPINGS.get(code)


def map_icd10(code: str) -> ICD10Mapping | None:
    return ICD10_MAPPINGS.get(code)


def condition_profile(icd10_code: str) -> dict[str, Any] | None:
    mapping = ICD10_MAPPINGS.get(icd10_code)
    if mapping is None:
        return None
    return {
        "condition": mapping.condition,
        "primary_layer": mapping.scpn_layer,
        "deficit_pattern": mapping.layer_deficit_pattern,
    }


def applicable_cpt_codes(session_duration_min: float) -> list[dict[str, Any]]:
    codes = []
    if session_duration_min >= 15:
        codes.append({"code": "90901", **CPT_CODES["90901"]})
    if session_duration_min >= 30:
        codes.append({"code": "90875", **CPT_CODES["90875"]})
        codes.append({"code": "96158", **CPT_CODES["96158"]})
    if session_duration_min >= 45:
        codes.append({"code": "90876", **CPT_CODES["90876"]})
    return codes
