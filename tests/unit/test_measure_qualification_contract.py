# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Measure Qualification Contract Tests
"""Closed V3 vocabulary, evidence custody and canonical revision tests."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from fluctara.contracts.measure_qualification import (
    AssessmentState,
    EligibleReview,
    MeasureQualificationCreate,
    MeasureQualificationEvidenceAppend,
    MeasureQualificationRevision,
    MetricCriterion,
    MetricKind,
    QualificationEvidence,
    QualificationStage,
    StageAssessment,
    StageTransitionRequest,
    build_measure_qualification_revision,
    canonical_measure_qualification_json,
    measure_qualification_digest,
    parse_measure_qualification,
    required_metric_kinds,
    stage_evidence_templates,
)
from fluctara.contracts.qualification import QualificationTarget
from fluctara.qualification.policy import unresolved_measure_adverse

FIXTURE = Path("tests/fixtures/measure_qualification_v1_examples.json")
BASE_FIXTURE = Path("tests/fixtures/qualification_claim_v1_examples.json")
SCHEMA = Path("schemas/fluctara.measure-qualification.v1.schema.json")
NOW = datetime(2026, 8, 27, 14, 0, tzinfo=UTC)


def _examples() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE.read_text()))


def _target() -> QualificationTarget:
    return QualificationTarget.model_validate(
        json.loads(BASE_FIXTURE.read_text())["create_request"]["target"]
    )


def _evidence(key: str = "verification_positive") -> QualificationEvidence:
    return QualificationEvidence.model_validate(deepcopy(_examples()[key]))


def _review(key: str = "verification_review") -> EligibleReview:
    return EligibleReview.model_validate(deepcopy(_examples()[key]))


def _revision(
    *,
    stages: tuple[StageAssessment, ...] | None = None,
    evidence: tuple[QualificationEvidence, ...] = (),
    reviews: tuple[EligibleReview, ...] = (),
) -> MeasureQualificationRevision:
    return build_measure_qualification_revision(
        measure_qualification_id="measure-qualification.alpha",
        revision=1,
        qualification_id="qualification.alpha",
        base_claim_version=1,
        base_claim_sha256="a" * 64,
        target=_target(),
        context_of_use="Non-clinical signal-quality research",
        population_context="Synthetic and consenting adult research records",
        stages=stages or tuple(StageAssessment(stage=stage) for stage in QualificationStage),
        evidence=evidence,
        reviews=reviews,
        operator_id="operator.research",
        created_at=NOW,
        previous_revision_sha256=None,
    )


def test_representative_create_evidence_and_reviews_are_valid() -> None:
    examples = _examples()
    assert MeasureQualificationCreate.model_validate(examples["create_request"])
    assert _evidence().stage is QualificationStage.VERIFICATION
    assert _evidence("analytical_positive").stage is QualificationStage.ANALYTICAL_VALIDATION
    assert _review().role.value == "engineering"
    assert _review("analytical_review").role.value == "analytical"


def test_templates_preserve_three_independent_responsibilities() -> None:
    templates = stage_evidence_templates()
    assert tuple(item.stage for item in templates) == tuple(QualificationStage)
    assert required_metric_kinds(QualificationStage.VERIFICATION) == {
        item.kind for item in _evidence().metrics
    }
    assert required_metric_kinds(QualificationStage.ANALYTICAL_VALIDATION) == {
        item.kind for item in _evidence("analytical_positive").metrics
    }
    assert templates[2].required_supporting_review_roles[0].value == "clinical"


def test_published_schema_accepts_canonical_partner_artifact() -> None:
    schema = json.loads(SCHEMA.read_text())
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(
        schema,
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    ).validate(json.loads(canonical_measure_qualification_json(_revision())))


def test_metric_requires_acceptance_bound() -> None:
    with pytest.raises(ValidationError, match="requires an acceptance bound"):
        MetricCriterion(
            kind=MetricKind.ACCURACY,
            estimate=1.0,
            unit="fraction",
            method="Exact",
        )


def test_metric_rejects_reversed_acceptance_bounds() -> None:
    with pytest.raises(ValidationError, match="minimum exceeds"):
        MetricCriterion(
            kind=MetricKind.BIAS,
            estimate=0.0,
            unit="fraction",
            method="Signed",
            acceptance_minimum=1.0,
            acceptance_maximum=0.0,
        )


def test_metric_requires_complete_confidence_interval() -> None:
    with pytest.raises(ValidationError, match="requires both bounds"):
        MetricCriterion(
            kind=MetricKind.ACCURACY,
            estimate=0.9,
            unit="fraction",
            method="Agreement",
            acceptance_minimum=0.8,
            confidence_lower=0.7,
        )


def test_metric_estimate_must_lie_in_confidence_interval() -> None:
    with pytest.raises(ValidationError, match="inside its confidence interval"):
        MetricCriterion(
            kind=MetricKind.ACCURACY,
            estimate=0.9,
            unit="fraction",
            method="Agreement",
            acceptance_minimum=0.8,
            confidence_lower=0.91,
            confidence_upper=0.99,
        )


def test_metric_acceptance_evaluates_minimum_and_maximum() -> None:
    passing = _evidence().metrics[0]
    failing = passing.model_copy(update={"estimate": 0.5})
    assert passing.meets_acceptance()
    assert not failing.meets_acceptance()
    maximum = _evidence().metrics[1]
    assert maximum.meets_acceptance()
    assert not maximum.model_copy(update={"estimate": 0.5}).meets_acceptance()


def test_evidence_expiry_must_follow_observation() -> None:
    value = deepcopy(_examples()["verification_positive"])
    value["expires_at"] = value["observed_at"]
    with pytest.raises(ValidationError, match="expiry must follow"):
        QualificationEvidence.model_validate(value)


def test_evidence_and_review_times_require_utc_offsets() -> None:
    evidence = deepcopy(_examples()["verification_positive"])
    evidence["observed_at"] = "2026-08-27T12:00:00"
    with pytest.raises(ValidationError, match="must include a UTC offset"):
        QualificationEvidence.model_validate(evidence)
    review = deepcopy(_examples()["verification_review"])
    review["reviewed_at"] = "2026-08-27T12:00:00"
    with pytest.raises(ValidationError, match="must include a UTC offset"):
        EligibleReview.model_validate(review)


def test_evidence_metric_kinds_are_unique() -> None:
    value = deepcopy(_examples()["verification_positive"])
    value["metrics"].append(deepcopy(value["metrics"][0]))
    with pytest.raises(ValidationError, match="metric kinds must be unique"):
        QualificationEvidence.model_validate(value)


def test_resolved_evidence_ids_are_sorted_unique_and_not_self() -> None:
    value = deepcopy(_examples()["verification_positive"])
    value["resolves_evidence_ids"] = ["z", "a"]
    with pytest.raises(ValidationError, match="unique and ascending"):
        QualificationEvidence.model_validate(value)
    value["resolves_evidence_ids"] = [value["evidence_id"]]
    with pytest.raises(ValidationError, match="cannot resolve itself"):
        QualificationEvidence.model_validate(value)


def test_only_positive_evidence_may_resolve_prior_evidence() -> None:
    value = deepcopy(_examples()["verification_negative"])
    value["resolves_evidence_ids"] = ["measure-evidence.prior"]
    with pytest.raises(ValidationError, match="only positive evidence"):
        QualificationEvidence.model_validate(value)


@pytest.mark.parametrize(("days_left", "blocks"), [(1, False), (-1, True), (None, False)])
def test_a_correction_covers_adverse_evidence_until_its_deadline(
    days_left: int | None, blocks: bool
) -> None:
    """Check dated and open-ended corrections at call time and at explicit review times."""
    now = datetime.now(UTC)
    examples = _examples()
    adverse = QualificationEvidence.model_validate(
        examples["verification_negative"] | {"observed_at": now - timedelta(days=3)}
    )
    deadline = now + timedelta(days=days_left) if days_left is not None else None
    correction = QualificationEvidence.model_validate(
        examples["verification_positive"]
        | {
            "evidence_id": "measure-evidence.verification.correction",
            "observed_at": now - timedelta(days=2),
            "expires_at": deadline,
            "resolves_evidence_ids": (adverse.evidence_id,),
        }
    )
    expected = {adverse.evidence_id} if blocks else set()
    items = (adverse, correction)
    stage = QualificationStage.VERIFICATION
    assert unresolved_measure_adverse(items, stage) == expected
    if deadline is None:
        last = datetime.max.replace(tzinfo=UTC)
        assert unresolved_measure_adverse(iter(items), stage, now=last) == set()
        return
    before = deadline - timedelta(microseconds=1)
    assert unresolved_measure_adverse(items, stage, now=before) == set()
    assert unresolved_measure_adverse(items, stage, now=deadline) == {adverse.evidence_id}


def test_negative_and_inconclusive_evidence_require_limitations() -> None:
    value = deepcopy(_examples()["verification_negative"])
    value["limitations"] = []
    with pytest.raises(ValidationError, match="requires limitations"):
        QualificationEvidence.model_validate(value)


def test_clinical_evidence_requires_study_and_ethics_references() -> None:
    value = deepcopy(_examples()["verification_negative"])
    value["stage"] = "clinical_validation"
    with pytest.raises(ValidationError, match="requires study and ethics"):
        QualificationEvidence.model_validate(value)


def test_negative_clinical_evidence_may_retain_required_authority_references() -> None:
    value = deepcopy(_examples()["verification_negative"])
    value.update(
        {
            "evidence_id": "measure-evidence.clinical.negative",
            "stage": "clinical_validation",
            "study_registration_ref": "registry:study:synthetic-negative",
            "ethics_or_regulatory_ref": "registry:ethics:synthetic-negative",
        }
    )
    assert (
        QualificationEvidence.model_validate(value).stage is QualificationStage.CLINICAL_VALIDATION
    )


def test_nonclinical_evidence_rejects_clinical_references() -> None:
    value = deepcopy(_examples()["verification_positive"])
    value["study_registration_ref"] = "registry:study:synthetic"
    with pytest.raises(ValidationError, match="reserved for clinical evidence"):
        QualificationEvidence.model_validate(value)


def test_evaluated_stage_requires_evidence() -> None:
    with pytest.raises(ValidationError, match="requires retained evidence"):
        StageAssessment(
            stage=QualificationStage.VERIFICATION,
            state=AssessmentState.FAILED,
        )


def test_active_stage_requires_expiry_and_limited_state_requires_limitations() -> None:
    with pytest.raises(ValidationError, match="requires an expiry"):
        StageAssessment(
            stage=QualificationStage.VERIFICATION,
            state=AssessmentState.PASSED,
            evidence_ids=("measure-evidence.verification.positive",),
        )
    with pytest.raises(ValidationError, match="requires limitations"):
        StageAssessment(
            stage=QualificationStage.VERIFICATION,
            state=AssessmentState.LIMITED,
            evidence_ids=("measure-evidence.verification.positive",),
            expires_at=NOW,
        )


def test_nonactive_stage_rejects_expiry_and_passed_rejects_limitations() -> None:
    with pytest.raises(ValidationError, match="only active or expired"):
        StageAssessment(
            stage=QualificationStage.VERIFICATION,
            state=AssessmentState.PLANNED,
            expires_at=NOW,
        )
    with pytest.raises(ValidationError, match="cannot carry limitations"):
        StageAssessment(
            stage=QualificationStage.VERIFICATION,
            state=AssessmentState.PASSED,
            evidence_ids=("measure-evidence.verification.positive",),
            expires_at=NOW,
            limitations=("Unexpected",),
        )


def test_evidence_append_requires_content_and_unique_ids() -> None:
    with pytest.raises(ValidationError, match="requires evidence or reviews"):
        MeasureQualificationEvidenceAppend(expected_revision=1)
    with pytest.raises(ValidationError, match="evidence ids must be unique"):
        MeasureQualificationEvidenceAppend(
            expected_revision=1,
            evidence=(_evidence(), _evidence()),
        )
    with pytest.raises(ValidationError, match="review ids must be unique"):
        MeasureQualificationEvidenceAppend(
            expected_revision=1,
            reviews=(_review(), _review()),
        )


def test_transition_references_are_sorted_unique() -> None:
    with pytest.raises(ValidationError, match="evidence ids must be unique"):
        StageTransitionRequest(
            expected_revision=1,
            stage=QualificationStage.VERIFICATION,
            target_state=AssessmentState.IN_PROGRESS,
            evidence_ids=("z", "a"),
        )
    with pytest.raises(ValidationError, match="review ids must be unique"):
        StageTransitionRequest(
            expected_revision=1,
            stage=QualificationStage.VERIFICATION,
            target_state=AssessmentState.IN_PROGRESS,
            review_ids=("z", "a"),
        )


def test_revision_round_trip_preserves_canonical_digest() -> None:
    revision = _revision()
    encoded = canonical_measure_qualification_json(revision)
    assert parse_measure_qualification(encoded) == revision
    assert parse_measure_qualification(encoded.encode()) == revision
    assert parse_measure_qualification(json.loads(encoded)) == revision
    assert measure_qualification_digest(revision) == revision.revision_sha256


def test_revision_rejects_naive_time_and_invalid_predecessor_shape() -> None:
    payload = _revision().model_dump(mode="python", by_alias=True)
    payload["created_at"] = NOW.replace(tzinfo=None)
    with pytest.raises(ValidationError, match="must include a UTC offset"):
        MeasureQualificationRevision.model_validate(payload)
    payload = _revision().model_dump(mode="python", by_alias=True)
    payload["previous_revision_sha256"] = "b" * 64
    with pytest.raises(ValidationError, match="only revision one"):
        MeasureQualificationRevision.model_validate(payload)


def test_revision_requires_complete_ordered_stage_inventory() -> None:
    stages = tuple(StageAssessment(stage=stage) for stage in reversed(QualificationStage))
    with pytest.raises(ValidationError, match="complete V3 order"):
        _revision(stages=stages)


def test_revision_rejects_duplicate_evidence_and_reviews() -> None:
    evidence = _evidence()
    with pytest.raises(ValidationError, match="evidence ids must be unique"):
        _revision(evidence=(evidence, evidence))
    review = _review()
    with pytest.raises(ValidationError, match="review ids must be unique"):
        _revision(reviews=(review, review))


def test_revision_rejects_absent_or_cross_stage_references() -> None:
    evidence = _evidence()
    stages = list(StageAssessment(stage=stage) for stage in QualificationStage)
    stages[0] = StageAssessment(
        stage=QualificationStage.VERIFICATION,
        state=AssessmentState.FAILED,
        evidence_ids=("measure-evidence.absent",),
    )
    with pytest.raises(ValidationError, match="evidence reference is absent"):
        _revision(stages=tuple(stages), evidence=(evidence,))
    stages[0] = StageAssessment(
        stage=QualificationStage.VERIFICATION,
        state=AssessmentState.FAILED,
        evidence_ids=("measure-evidence.analytical.positive",),
    )
    with pytest.raises(ValidationError, match="belongs to another stage"):
        _revision(stages=tuple(stages), evidence=(_evidence("analytical_positive"),))


def test_revision_rejects_absent_or_cross_stage_review_references() -> None:
    review = _review()
    stages = list(StageAssessment(stage=stage) for stage in QualificationStage)
    stages[0] = StageAssessment(
        stage=QualificationStage.VERIFICATION,
        review_ids=("review.absent",),
    )
    with pytest.raises(ValidationError, match="review reference is absent"):
        _revision(stages=tuple(stages), reviews=(review,))
    stages[0] = StageAssessment(
        stage=QualificationStage.VERIFICATION,
        review_ids=("measure-review.analytical.independent",),
    )
    with pytest.raises(ValidationError, match="belongs to another stage"):
        _revision(stages=tuple(stages), reviews=(_review("analytical_review"),))


def test_revision_rejects_digest_mismatch() -> None:
    payload = _revision().model_dump(mode="python", by_alias=True)
    payload["revision_sha256"] = "f" * 64
    with pytest.raises(ValidationError, match="digest does not match"):
        MeasureQualificationRevision.model_validate(payload)
