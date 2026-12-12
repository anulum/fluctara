# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Self-tracking protocol contract tests
"""Reject ambiguous designs, post-hoc changes, and malformed schedules."""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from fluctara.contracts.self_tracking_results import (
    ConditionSummary,
    PeriodObservationCreate,
    StudyAnalysis,
    StudyAnalysisV2,
    StudyEventCreate,
    StudyExport,
    StudySnapshot,
    study_export_digest,
)
from fluctara.contracts.self_tracking_study import (
    AdverseSeverity,
    ConditionCode,
    PeriodPhase,
    PeriodPlan,
    ProgrammeSelection,
    StudyProtocol,
    StudyStatus,
    adverse_severity_label,
)
from fluctara.experiments.analysis import analyse_study
from fluctara.experiments.assignment import build_protocol
from tests.unit.test_experiment_assignment import NOW, _outcome, _programme, _request


def _protocol() -> StudyProtocol:
    return build_protocol(
        study_id="study-contract",
        request=_request(cycles=2),
        programme_a=_programme("a"),
        programme_b=_programme("b"),
        outcome_registry=_outcome(),
        created_at=NOW,
    )


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        (
            {
                "programme_b": ProgrammeSelection(
                    programme_id="programme.a",
                    version="1.0.0",
                    qualification_id="qualification.other",
                )
            },
            "must be different",
        ),
        ({"washout_days": 0, "early_measurement_exclusion_days": 0}, "requires washout"),
        ({"period_days": 3, "early_measurement_exclusion_days": 3}, "leave analyzable"),
    ],
)
def test_study_design_rejects_ambiguous_comparisons(
    changes: dict[str, object], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        _request(**changes)


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (
            {
                "period_index": 0,
                "phase": "baseline",
                "condition": "baseline",
                "start_day": 2,
                "end_day": 2,
            },
            "end_day",
        ),
        (
            {"period_index": 0, "phase": "intervention", "start_day": 0, "end_day": 2},
            "condition A or B",
        ),
        (
            {
                "period_index": 0,
                "phase": "intervention",
                "condition": "A",
                "start_day": 0,
                "end_day": 2,
                "analysis_starts_day": 0,
            },
            "belong to a cycle",
        ),
        (
            {
                "period_index": 0,
                "phase": "baseline",
                "condition": "A",
                "start_day": 0,
                "end_day": 2,
            },
            "baseline condition",
        ),
        (
            {
                "period_index": 0,
                "phase": "washout",
                "condition": "baseline",
                "start_day": 0,
                "end_day": 2,
            },
            "cannot carry",
        ),
        (
            {
                "period_index": 0,
                "cycle_index": 0,
                "phase": "washout",
                "start_day": 0,
                "end_day": 2,
            },
            "belong to a cycle",
        ),
        (
            {
                "period_index": 0,
                "phase": "washout",
                "start_day": 0,
                "end_day": 2,
                "analysis_starts_day": 1,
            },
            "analysis_starts_day",
        ),
        (
            {
                "period_index": 0,
                "cycle_index": 0,
                "phase": "intervention",
                "condition": "A",
                "start_day": 0,
                "end_day": 2,
            },
            "analysis_starts_day",
        ),
        (
            {
                "period_index": 0,
                "cycle_index": 0,
                "phase": "intervention",
                "condition": "A",
                "start_day": 0,
                "end_day": 2,
                "analysis_starts_day": 2,
            },
            "fall inside",
        ),
    ],
)
def test_period_contract_rejects_inconsistent_phase_rows(
    payload: dict[str, object], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        PeriodPlan.model_validate(payload)


def test_valid_period_shapes_cover_baseline_washout_and_intervention() -> None:
    assert (
        PeriodPlan(
            period_index=0,
            phase=PeriodPhase.BASELINE,
            condition=ConditionCode.BASELINE,
            start_day=0,
            end_day=1,
        ).condition
        is ConditionCode.BASELINE
    )
    assert (
        PeriodPlan(
            period_index=1,
            phase=PeriodPhase.WASHOUT,
            start_day=1,
            end_day=2,
        ).condition
        is None
    )
    assert (
        PeriodPlan(
            period_index=2,
            cycle_index=0,
            phase=PeriodPhase.INTERVENTION,
            condition=ConditionCode.A,
            start_day=2,
            end_day=4,
            analysis_starts_day=2,
        ).cycle_index
        == 0
    )


def test_protocol_rejects_naive_time_tampering_and_noncontiguous_schedule() -> None:
    valid = _protocol().model_dump(mode="python", by_alias=True)
    naive = deepcopy(valid)
    naive["created_at"] = datetime(2026, 8, 27)
    with pytest.raises(ValidationError, match="UTC offset"):
        StudyProtocol.model_validate(naive)

    changed = deepcopy(valid)
    changed["title"] = "Switched after start"
    with pytest.raises(ValidationError, match="does not authenticate"):
        StudyProtocol.model_validate(changed)

    schedule = deepcopy(valid)
    schedule["schedule"][1]["period_index"] = 9
    with pytest.raises(ValidationError, match="contiguous"):
        StudyProtocol.model_validate(schedule)


@pytest.mark.parametrize(
    "payload",
    [
        {"outcome_value": None, "missing_reason": None},
        {"outcome_value": 2.0, "missing_reason": "also missing"},
    ],
)
def test_observation_contract_requires_one_explicit_value_state(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError, match="either outcome_value or missing_reason"):
        PeriodObservationCreate.model_validate(
            {"protocol_sha256": "a" * 64, "adherence": 1.0, **payload}
        )


@pytest.mark.parametrize(
    "payload",
    [
        {"kind": "adverse_event", "severity": None},
        {"kind": "deviation", "severity": "mild"},
        {"kind": "safety_veto", "severity": None},
    ],
)
def test_event_contract_reserves_system_and_adverse_semantics(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        StudyEventCreate.model_validate(
            {
                "protocol_sha256": "a" * 64,
                "description": "Event",
                **payload,
            }
        )


def test_export_digest_detects_tampering() -> None:
    protocol = _protocol()

    snapshot = StudySnapshot(
        protocol=protocol,
        status=StudyStatus.ACTIVE,
        observations=(),
        events=(),
        updated_at=NOW,
    )
    summary = ConditionSummary(
        condition=ConditionCode.A,
        observed_periods=0,
        missing_periods=2,
        low_adherence_periods=0,
        mean=None,
    )
    summary_b = ConditionSummary(
        condition=ConditionCode.B,
        observed_periods=0,
        missing_periods=2,
        low_adherence_periods=0,
        mean=None,
    )
    analysis = StudyAnalysis(
        study_id=protocol.study_id,
        protocol_sha256=protocol.protocol_sha256,
        primary_outcome_id="outcome.focus",
        unit="{score}",
        status="insufficient_data",
        condition_a=summary,
        condition_b=summary_b,
        mean_difference_b_minus_a=None,
        exact_randomization_p_value=None,
        analyzable_cycles=0,
        carryover_handling="Prespecified washout.",
        missingness_handling="prespecified_complete_periods_only",
        claim_ceiling="within_person_descriptive_comparison",
        limitations=("No observations.",),
    )
    unchecked = StudyExport.model_construct(
        snapshot=snapshot,
        analysis=analysis,
        exported_at=NOW,
        export_sha256="0" * 64,
    )
    valid = StudyExport(
        snapshot=snapshot,
        analysis=analysis,
        exported_at=NOW,
        export_sha256=study_export_digest(unchecked),
    )
    assert valid.export_sha256 != "0" * 64
    with pytest.raises(ValidationError, match="does not authenticate"):
        StudyExport.model_validate(
            {**valid.model_dump(mode="python"), "exported_at": datetime.now(UTC)}
        )


def test_historical_v1_export_validates_with_original_digest() -> None:
    """Verify an actual v1 fixture emitted by the previous calculator."""
    fixture = Path(__file__).resolve().parents[1] / "fixtures" / "self_tracking_export_v1.json"
    original = fixture.read_text(encoding="utf-8")
    archived = StudyExport.model_validate_json(original)
    assert archived.schema_id == "fluctara.self-tracking-export.v1"
    assert archived.model_dump_json(by_alias=True, indent=2) + "\n" == original
    assert archived.analysis.exact_randomization_p_value == 1.0
    assert not isinstance(archived.analysis, StudyAnalysisV2)

    updated = analyse_study(archived.snapshot.protocol, archived.snapshot.observations)
    assert updated.exact_randomization_p_value == 0.5
    assert updated.calculation_version == "sign_flip_binary64_v2"


def test_export_rejects_analysis_version_mismatches_before_digest_verification() -> None:
    """Do not permit the new calculation to masquerade as a historical envelope."""
    fixture = Path(__file__).resolve().parents[1] / "fixtures" / "self_tracking_export_v1.json"
    archived = StudyExport.model_validate_json(fixture.read_text(encoding="utf-8"))
    updated = analyse_study(archived.snapshot.protocol, archived.snapshot.observations)
    with pytest.raises(ValidationError, match="calculation version must match"):
        StudyExport.model_validate({**archived.model_dump(by_alias=True), "analysis": updated})
    with pytest.raises(ValidationError, match="calculation version must match"):
        StudyExport.model_validate(
            {**archived.model_dump(by_alias=True), "schema": "fluctara.self-tracking-export.v2"}
        )


@pytest.mark.parametrize("label", [level.value for level in AdverseSeverity])
def test_every_adverse_severity_label_is_returned_as_given(label: str) -> None:
    """Each vocabulary label, as text or as the enum member, comes back as plain text."""
    assert adverse_severity_label(label) == label
    assert type(adverse_severity_label(AdverseSeverity(label))) is str


@pytest.mark.parametrize("value", ["MILD", "", "critical", "life_threatening", None, 2])
def test_a_label_outside_the_vocabulary_is_refused_with_the_accepted_values(
    value: object,
) -> None:
    """No default and no mapping: anything else raises and names the four labels."""
    with pytest.raises(ValueError, match="mild, moderate, severe, urgent_help_suggested"):
        adverse_severity_label(value)
