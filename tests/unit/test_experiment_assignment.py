# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Deterministic self-tracking assignment tests
"""Exercise reproducible balanced schedules through the public builder."""

from __future__ import annotations

from datetime import UTC, datetime

from fluctara.contracts.self_tracking_study import (
    ConditionCode,
    FrozenOutcomeRegistry,
    FrozenProgramme,
    ProgrammeSelection,
    StudyCreate,
)
from fluctara.experiments.assignment import build_protocol

NOW = datetime(2026, 8, 27, 16, 30, tzinfo=UTC)


def _programme(label: str) -> FrozenProgramme:
    return FrozenProgramme(
        programme_id=f"programme.{label}",
        version="1.0.0",
        name=f"Programme {label.upper()}",
        content_sha256=("a" if label == "a" else "b") * 64,
        qualification_id=f"qualification.{label}",
        qualification_version=1,
        qualification_sha256=("c" if label == "a" else "d") * 64,
    )


def _outcome() -> FrozenOutcomeRegistry:
    return FrozenOutcomeRegistry(
        registry_id="registry.personal",
        revision=2,
        registry_sha256="e" * 64,
        primary_outcome_id="outcome.focus",
        primary_outcome_label="Self-reported focus",
        unit="{score}",
        direction="higher_better",
    )


def _request(**changes: object) -> StudyCreate:
    payload: dict[str, object] = {
        "title": "Focus comparison",
        "programme_a": ProgrammeSelection(
            programme_id="programme.a",
            version="1.0.0",
            qualification_id="qualification.a",
        ),
        "programme_b": ProgrammeSelection(
            programme_id="programme.b",
            version="1.0.0",
            qualification_id="qualification.b",
        ),
        "baseline_days": 2,
        "period_days": 3,
        "washout_days": 1,
        "early_measurement_exclusion_days": 1,
        "cycles": 3,
        "outcome_registry_id": "registry.personal",
        "primary_outcome_id": "outcome.focus",
        "limitations_acknowledged": True,
    }
    payload.update(changes)
    return StudyCreate.model_validate(payload)


def test_public_builder_is_deterministic_balanced_and_content_addressed() -> None:
    first = build_protocol(
        study_id="study-one",
        request=_request(),
        programme_a=_programme("a"),
        programme_b=_programme("b"),
        outcome_registry=_outcome(),
        created_at=NOW,
    )
    second = build_protocol(
        study_id="study-one",
        request=_request(),
        programme_a=_programme("a"),
        programme_b=_programme("b"),
        outcome_registry=_outcome(),
        created_at=NOW,
    )

    assert first == second
    assert first.protocol_sha256 != "0" * 64
    assert len(first.schedule) == 12
    assert first.schedule[0].condition is ConditionCode.BASELINE
    interventions = [item for item in first.schedule if item.cycle_index is not None]
    assert [item.period_index for item in first.schedule] == list(range(12))
    assert all(
        {item.condition for item in interventions if item.cycle_index == cycle}
        == {ConditionCode.A, ConditionCode.B}
        for cycle in range(3)
    )
    assert all(item.analysis_starts_day == item.start_day + 1 for item in interventions)


def test_assignment_changes_with_study_identity_and_omits_zero_length_washout() -> None:
    no_washout = _request(washout_days=0, early_measurement_exclusion_days=1)
    first = build_protocol(
        study_id="study-one",
        request=no_washout,
        programme_a=_programme("a"),
        programme_b=_programme("b"),
        outcome_registry=_outcome(),
        created_at=NOW,
    )
    second = build_protocol(
        study_id="study-two",
        request=no_washout,
        programme_a=_programme("a"),
        programme_b=_programme("b"),
        outcome_registry=_outcome(),
        created_at=NOW,
    )

    assert len(first.schedule) == 7
    assert first.assignment_seed_sha256 != second.assignment_seed_sha256
