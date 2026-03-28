# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Minimal FHIR R4 resource generation for session outcomes."""

from __future__ import annotations

from typing import Any

from fluctara.clinical.outcomes import SessionOutcome


def session_to_observation(outcome: SessionOutcome) -> dict[str, Any]:
    """Convert a SessionOutcome into a FHIR R4 Observation resource."""
    return {
        "resourceType": "Observation",
        "id": outcome.session_id,
        "status": "final",
        "code": {
            "coding": [
                {
                    "system": "https://fluctara.com/fhir/CodeSystem/entrainment",
                    "code": "evs-score",
                    "display": "Entrainment Verification Score",
                }
            ]
        },
        "effectiveDateTime": outcome.timestamp,
        "valueQuantity": {
            "value": outcome.evs_avg,
            "unit": "score",
            "system": "https://fluctara.com/fhir/units",
        },
        "component": [
            {
                "code": {"text": "evs_grade"},
                "valueString": outcome.evs_grade,
            },
            {
                "code": {"text": "evs_peak"},
                "valueQuantity": {"value": outcome.evs_peak, "unit": "score"},
            },
            {
                "code": {"text": "duration"},
                "valueQuantity": {"value": outcome.duration_s, "unit": "s"},
            },
            {
                "code": {"text": "protocol"},
                "valueString": outcome.protocol_id,
            },
        ],
    }


def compliance_to_care_plan(compliance: dict[str, Any]) -> dict[str, Any]:
    """Convert a compliance summary into a FHIR R4 CarePlan resource."""
    return {
        "resourceType": "CarePlan",
        "status": "active",
        "intent": "plan",
        "title": "Fluctara Entrainment Care Plan",
        "description": (
            f"{compliance.get('total_sessions', 0)} sessions completed, "
            f"avg EVS {compliance.get('avg_evs', 0)}"
        ),
        "activity": [
            {
                "detail": {
                    "status": "in-progress",
                    "description": "Audio entrainment sessions",
                    "dailyAmount": {"value": 1, "unit": "session"},
                }
            }
        ],
    }
