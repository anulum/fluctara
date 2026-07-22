# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Fhir

from __future__ import annotations

from typing import Any

from fluctara.clinical.fhir import compliance_to_care_plan, session_to_observation
from fluctara.clinical.outcomes import SessionOutcome


def _outcome() -> Any:
    return SessionOutcome(
        session_id="abc123",
        protocol_id="instant_calm",
        duration_s=600.0,
        evs_grade="B",
        evs_avg=65.0,
        evs_peak=82.0,
        timestamp="2026-02-24T12:00:00Z",
    )


def test_observation_resource_type() -> None:
    obs = session_to_observation(_outcome())
    assert obs["resourceType"] == "Observation"
    assert obs["status"] == "final"


def test_observation_has_required_fields() -> None:
    obs = session_to_observation(_outcome())
    assert "code" in obs
    assert "valueQuantity" in obs
    assert obs["valueQuantity"]["value"] == 65.0


def test_care_plan_resource() -> None:
    compliance = {"total_sessions": 10, "avg_evs": 72.5}
    cp = compliance_to_care_plan(compliance)
    assert cp["resourceType"] == "CarePlan"
    assert cp["status"] == "active"
    assert "10 sessions" in cp["description"]
