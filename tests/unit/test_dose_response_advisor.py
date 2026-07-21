# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Dose-Response Advisor
"""Exercise the grounded advisor over every advisory kind and severity."""

from __future__ import annotations

from fluctara.intelligence.dose_response import DoseResponseModel
from fluctara.intelligence.dose_response_advisor import (
    AdvisoryKind,
    AdvisorySeverity,
    DoseResponseAdvisor,
)


def _model(
    responses: list[float], *, duration_min: float = 20.0, **kwargs: float
) -> DoseResponseModel:
    model = DoseResponseModel(**kwargs)  # type: ignore[arg-type]
    for evs in responses:
        model.add_session(evs_score=evs, duration_min=duration_min)
    return model


def _kinds(advisories: list) -> set[AdvisoryKind]:
    return {advisory.kind for advisory in advisories}


def test_insufficient_data_when_no_sessions() -> None:
    advisories = DoseResponseAdvisor().advise(DoseResponseModel())
    assert len(advisories) == 1
    assert advisories[0].kind is AdvisoryKind.INSUFFICIENT_DATA
    assert advisories[0].severity is AdvisorySeverity.INFO


def test_strong_decline_warns_and_recommends_washout() -> None:
    advisories = DoseResponseAdvisor().advise(_model([80, 80, 50, 50]))  # retention 0.625
    kinds = _kinds(advisories)
    assert AdvisoryKind.TOLERANCE in kinds
    assert AdvisoryKind.WASHOUT in kinds
    tolerance = next(a for a in advisories if a.kind is AdvisoryKind.TOLERANCE)
    assert tolerance.severity is AdvisorySeverity.WARNING
    assert "tolerance is building" in tolerance.message
    # grounded in the model's own numbers: response 80 → 50 is a retention of 0.625
    assert dict(tolerance.evidence)["retention"] == 0.625
    # the washout duration is the model's own effect half-life, not a fabricated number
    washout = next(a for a in advisories if a.kind is AdvisoryKind.WASHOUT)
    assert dict(washout.evidence)["effect_half_life_h"] > 0


def test_mild_decline_is_a_notice() -> None:
    advisories = DoseResponseAdvisor().advise(_model([80, 80, 64, 64]))  # retention 0.8
    tolerance = next(a for a in advisories if a.kind is AdvisoryKind.TOLERANCE)
    assert tolerance.severity is AdvisorySeverity.NOTICE


def test_stable_response_raises_no_tolerance() -> None:
    advisories = DoseResponseAdvisor().advise(_model([70, 72, 71, 73]))
    assert AdvisoryKind.TOLERANCE not in _kinds(advisories)


def test_no_tolerance_below_three_sessions() -> None:
    advisories = DoseResponseAdvisor().advise(_model([70, 40]))  # steep but only 2 points
    assert AdvisoryKind.TOLERANCE not in _kinds(advisories)


def test_zero_baseline_response_is_not_tolerance() -> None:
    advisories = DoseResponseAdvisor().advise(_model([0, 0, 50, 50]))
    assert AdvisoryKind.TOLERANCE not in _kinds(advisories)


def test_near_ceiling_advises_spacing() -> None:
    advisories = DoseResponseAdvisor().advise(_model([100, 100, 100], duration_min=60.0, ed50=50.0))
    ceiling = next(a for a in advisories if a.kind is AdvisoryKind.CEILING)
    assert ceiling.severity is AdvisorySeverity.INFO
    assert "ceiling" in ceiling.message


def test_below_ceiling_gives_dosing_guidance() -> None:
    advisories = DoseResponseAdvisor().advise(_model([70, 72, 71, 73]))
    dosing = next(a for a in advisories if a.kind is AdvisoryKind.DOSING)
    assert "next session" in dosing.message
    assert dict(dosing.evidence)["next_session_h"] > 0


def test_zero_ceiling_falls_back_to_dosing() -> None:
    # A degenerate ceiling exercises the divide-by-zero guard → dosing, not ceiling.
    advisories = DoseResponseAdvisor().advise(_model([50], e_max=0.0))
    assert AdvisoryKind.DOSING in _kinds(advisories)
    assert AdvisoryKind.CEILING not in _kinds(advisories)
