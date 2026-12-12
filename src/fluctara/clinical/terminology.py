# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Terminology
"""Medical terminology: LOINC→SCPN layer mapping, ICD-10→condition profiles.

Procedure (CPT) codes are not kept here. The one reference list, with paraphrased
descriptors and no rates, is :data:`fluctara.clinicalcert.reference.PROCEDURE_CODES`, and
:func:`fluctara.clinicalcert.reference.procedure_codes_for_record` decides which codes a
record can carry. This module used to hold a second table with invented ``rate_usd``
values, the deleted code 97532 and health-behaviour codes, and assigned codes by session
length alone.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class LOINCMapping:
    """Associate a LOINC code with a local metric, SCPN layer and display text."""

    loinc_code: str
    metric: str
    scpn_layer: int
    description: str


@dataclass(frozen=True)
class ICD10Mapping:
    """Associate an ICD-10 code with Fluctara's model of a condition.

    The primary layer and per-layer offsets are application settings.
    They do not represent measurements of an individual.
    """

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


def map_loinc(code: str) -> LOINCMapping | None:
    """Look up an exact LOINC code, including its check digit.

    Return the registered metric mapping or ``None`` for an unknown key.
    """
    return LOINC_MAPPINGS.get(code)


def map_icd10(code: str) -> ICD10Mapping | None:
    """Look up an exact ICD-10 key in the local condition table.

    The lookup is case sensitive and returns ``None`` for unlisted subcodes.
    """
    return ICD10_MAPPINGS.get(code)


def condition_profile(icd10_code: str) -> dict[str, Any] | None:
    """Return the condition name, primary layer and layer offsets for a code.

    An unknown code returns ``None``. The outer dictionary is new, but
    ``deficit_pattern`` refers to the registered mapping. Copy it before
    changing individual offsets.
    """
    mapping = ICD10_MAPPINGS.get(icd10_code)
    if mapping is None:
        return None
    return {
        "condition": mapping.condition,
        "primary_layer": mapping.scpn_layer,
        "deficit_pattern": mapping.layer_deficit_pattern,
    }
