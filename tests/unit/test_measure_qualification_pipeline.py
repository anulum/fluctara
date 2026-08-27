# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Measure Qualification Pipeline Tests
"""Real relational lifecycle, owner-scope, expiry and integrity tests."""

from __future__ import annotations

import json
from collections.abc import Iterator
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import create_engine, delete, event, insert, update
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.contracts.measure_qualification import (
    AssessmentState,
    EligibleReview,
    MeasureQualificationCreate,
    MeasureQualificationEvidenceAppend,
    MetricCriterion,
    MetricKind,
    QualificationEvidence,
    QualificationStage,
    ReviewDecision,
    ReviewRole,
    StageTransitionRequest,
    measure_qualification_digest,
)
from fluctara.contracts.qualification import QualificationClaimCreate
from fluctara.db.models import Base, MeasureQualificationRevisionRecord
from fluctara.qualification.measure_pipeline import (
    MeasureQualificationConflictError,
    MeasureQualificationIntegrityError,
    MeasureQualificationNotFoundError,
    MeasureQualificationPipeline,
    MeasureQualificationTransitionError,
)
from fluctara.qualification.registry import QualificationRegistry

FIXTURE = Path("tests/fixtures/measure_qualification_v1_examples.json")
BASE_FIXTURE = Path("tests/fixtures/qualification_claim_v1_examples.json")
NOW = datetime(2026, 8, 27, 16, 0, tzinfo=UTC)
EXPIRY = NOW + timedelta(days=30)


class Clock:
    def __init__(self) -> None:
        self.value = NOW

    def __call__(self) -> datetime:
        return self.value


def _examples() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE.read_text()))


def _base_request(*, with_measure: bool = True) -> QualificationClaimCreate:
    payload = json.loads(BASE_FIXTURE.read_text())["create_request"]
    if not with_measure:
        payload["target"]["measure_ids"] = []
    return QualificationClaimCreate.model_validate(payload)


def _verification() -> QualificationEvidence:
    return QualificationEvidence.model_validate(_examples()["verification_positive"])


def _analytical() -> QualificationEvidence:
    return QualificationEvidence.model_validate(_examples()["analytical_positive"])


def _negative() -> QualificationEvidence:
    return QualificationEvidence.model_validate(_examples()["verification_negative"])


def _review(key: str = "verification_review") -> EligibleReview:
    return EligibleReview.model_validate(_examples()[key])


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = factory()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _create_base(
    db: Session,
    clock: Clock,
    *,
    owner: str = "owner.research",
    with_measure: bool = True,
) -> Any:
    return QualificationRegistry(db, now=clock).create_claim(
        owner,
        f"{owner}.operator",
        _base_request(with_measure=with_measure),
    )


def _create_pipeline(
    db: Session,
    clock: Clock,
    *,
    owner: str = "owner.research",
    aggregate_id: str | None = "measure-qualification.alpha",
) -> tuple[MeasureQualificationPipeline, Any]:
    base = _create_base(db, clock, owner=owner)
    request = deepcopy(_examples()["create_request"])
    request["measure_qualification_id"] = aggregate_id
    request["base_claim_version"] = base.version
    request["base_claim_sha256"] = base.claim_sha256
    pipeline = MeasureQualificationPipeline(db, now=clock)
    return pipeline, pipeline.create(
        owner,
        f"{owner}.operator",
        MeasureQualificationCreate.model_validate(request),
    )


def _append_verification(
    pipeline: MeasureQualificationPipeline,
    current: Any,
    *,
    owner: str = "owner.research",
    evidence: QualificationEvidence | None = None,
    review: EligibleReview | None = None,
) -> Any:
    return pipeline.append_evidence(
        owner,
        f"{owner}.operator",
        current.measure_qualification_id,
        MeasureQualificationEvidenceAppend(
            expected_revision=current.revision,
            evidence=(evidence or _verification(),),
            reviews=(review or _review(),),
        ),
    )


def _transition(
    pipeline: MeasureQualificationPipeline,
    current: Any,
    stage: QualificationStage,
    state: AssessmentState,
    *,
    owner: str = "owner.research",
    evidence_ids: tuple[str, ...] = (),
    review_ids: tuple[str, ...] = (),
    expires_at: datetime | None = None,
    limitations: tuple[str, ...] = (),
) -> Any:
    return pipeline.transition(
        owner,
        f"{owner}.operator",
        current.measure_qualification_id,
        StageTransitionRequest(
            expected_revision=current.revision,
            stage=stage,
            target_state=state,
            evidence_ids=evidence_ids,
            review_ids=review_ids,
            expires_at=expires_at,
            limitations=limitations,
        ),
    )


def _pass_verification(
    pipeline: MeasureQualificationPipeline,
    current: Any,
) -> Any:
    retained = _append_verification(pipeline, current)
    started = _transition(
        pipeline,
        retained,
        QualificationStage.VERIFICATION,
        AssessmentState.IN_PROGRESS,
    )
    return _transition(
        pipeline,
        started,
        QualificationStage.VERIFICATION,
        AssessmentState.PASSED,
        evidence_ids=("measure-evidence.verification.positive",),
        review_ids=("measure-review.verification.engineering",),
        expires_at=EXPIRY,
    )


def _pass_analytical(
    pipeline: MeasureQualificationPipeline,
    current: Any,
) -> Any:
    retained = pipeline.append_evidence(
        "owner.research",
        "owner.research.operator",
        current.measure_qualification_id,
        MeasureQualificationEvidenceAppend(
            expected_revision=current.revision,
            evidence=(_analytical(),),
            reviews=(_review("analytical_review"),),
        ),
    )
    started = _transition(
        pipeline,
        retained,
        QualificationStage.ANALYTICAL_VALIDATION,
        AssessmentState.IN_PROGRESS,
    )
    return _transition(
        pipeline,
        started,
        QualificationStage.ANALYTICAL_VALIDATION,
        AssessmentState.PASSED,
        evidence_ids=("measure-evidence.analytical.positive",),
        review_ids=("measure-review.analytical.independent",),
        expires_at=EXPIRY,
    )


def test_create_get_list_history_and_owner_isolation(db: Session) -> None:
    clock = Clock()
    pipeline, created = _create_pipeline(db, clock)
    assert created.revision == 1
    assert tuple(item.state for item in created.stages) == (
        AssessmentState.NOT_EVALUATED,
        AssessmentState.NOT_EVALUATED,
        AssessmentState.NOT_EVALUATED,
    )
    assert pipeline.get("owner.research", created.measure_qualification_id) == created
    assert pipeline.history("owner.research", created.measure_qualification_id) == (created,)
    assert pipeline.verify("owner.research", created.measure_qualification_id)
    assert pipeline.list("owner.research") == (created,)
    assert pipeline.list("owner.research", qualification_id=created.qualification_id) == (created,)
    assert pipeline.list("owner.research", context_of_use=created.context_of_use) == (created,)
    assert pipeline.list("owner.research", context_of_use="Absent") == ()
    assert pipeline.list("other.owner") == ()
    with pytest.raises(MeasureQualificationNotFoundError, match="not found"):
        pipeline.get("other.owner", created.measure_qualification_id)


def test_generated_id_duplicate_id_and_base_claim_guards(db: Session) -> None:
    clock = Clock()
    pipeline, generated = _create_pipeline(db, clock, aggregate_id=None)
    assert generated.measure_qualification_id.startswith("measure-qualification-")
    request = deepcopy(_examples()["create_request"])
    request["measure_qualification_id"] = generated.measure_qualification_id
    request["base_claim_version"] = generated.base_claim_version
    request["base_claim_sha256"] = generated.base_claim_sha256
    with pytest.raises(MeasureQualificationConflictError, match="already exists"):
        pipeline.create(
            "owner.research",
            "owner.research.operator",
            MeasureQualificationCreate.model_validate(request),
        )
    request["measure_qualification_id"] = "measure-qualification.mismatch"
    request["base_claim_sha256"] = "f" * 64
    with pytest.raises(MeasureQualificationConflictError, match="does not match"):
        pipeline.create(
            "owner.research",
            "owner.research.operator",
            MeasureQualificationCreate.model_validate(request),
        )
    request["qualification_id"] = "qualification.absent"
    with pytest.raises(MeasureQualificationNotFoundError, match="base qualification"):
        pipeline.create(
            "owner.research",
            "owner.research.operator",
            MeasureQualificationCreate.model_validate(request),
        )


def test_base_claim_requires_measure(db: Session) -> None:
    clock = Clock()
    base = _create_base(db, clock, with_measure=False)
    request = deepcopy(_examples()["create_request"])
    request["base_claim_version"] = base.version
    request["base_claim_sha256"] = base.claim_sha256
    with pytest.raises(MeasureQualificationTransitionError, match="at least one base measure"):
        MeasureQualificationPipeline(db, now=clock).create(
            "owner.research",
            "owner.research.operator",
            MeasureQualificationCreate.model_validate(request),
        )


def test_verification_and_analytical_pass_independently(db: Session) -> None:
    clock = Clock()
    pipeline, created = _create_pipeline(db, clock)
    verification = _pass_verification(pipeline, created)
    assert verification.stages[0].state is AssessmentState.PASSED
    assert verification.stages[1].state is AssessmentState.NOT_EVALUATED
    analytical = _pass_analytical(pipeline, verification)
    assert analytical.stages[0].state is AssessmentState.PASSED
    assert analytical.stages[1].state is AssessmentState.PASSED
    assert analytical.stages[2].state is AssessmentState.NOT_EVALUATED
    assert len(pipeline.history("owner.research", created.measure_qualification_id)) == 7


def test_analytical_pass_requires_current_verification(db: Session) -> None:
    clock = Clock()
    pipeline, created = _create_pipeline(db, clock)
    retained = pipeline.append_evidence(
        "owner.research",
        "owner.research.operator",
        created.measure_qualification_id,
        MeasureQualificationEvidenceAppend(
            expected_revision=1,
            evidence=(_analytical(),),
            reviews=(_review("analytical_review"),),
        ),
    )
    started = _transition(
        pipeline,
        retained,
        QualificationStage.ANALYTICAL_VALIDATION,
        AssessmentState.IN_PROGRESS,
    )
    with pytest.raises(MeasureQualificationTransitionError, match="requires current verification"):
        _transition(
            pipeline,
            started,
            QualificationStage.ANALYTICAL_VALIDATION,
            AssessmentState.PASSED,
            evidence_ids=("measure-evidence.analytical.positive",),
            review_ids=("measure-review.analytical.independent",),
            expires_at=EXPIRY,
        )


def test_active_stage_requires_complete_passing_metrics_and_review(db: Session) -> None:
    clock = Clock()
    pipeline, created = _create_pipeline(db, clock)
    incomplete = _verification().model_copy(update={"metrics": (_verification().metrics[0],)})
    retained = _append_verification(pipeline, created, evidence=incomplete)
    started = _transition(
        pipeline,
        retained,
        QualificationStage.VERIFICATION,
        AssessmentState.IN_PROGRESS,
    )
    with pytest.raises(MeasureQualificationTransitionError, match="lacks required metric"):
        _transition(
            pipeline,
            started,
            QualificationStage.VERIFICATION,
            AssessmentState.PASSED,
            evidence_ids=(incomplete.evidence_id,),
            review_ids=("measure-review.verification.engineering",),
            expires_at=EXPIRY,
        )

    failing_metric = (
        _verification()
        .metrics[0]
        .model_copy(update={"estimate": 0.5, "confidence_lower": 0.4, "confidence_upper": 0.6})
    )
    failing = _verification().model_copy(
        update={
            "evidence_id": "measure-evidence.verification.failing",
            "metrics": (
                failing_metric,
                _verification().metrics[1],
            ),
        }
    )
    retained = pipeline.append_evidence(
        "owner.research",
        "owner.research.operator",
        started.measure_qualification_id,
        MeasureQualificationEvidenceAppend(
            expected_revision=started.revision,
            evidence=(failing,),
        ),
    )
    with pytest.raises(MeasureQualificationTransitionError, match="does not meet acceptance"):
        _transition(
            pipeline,
            retained,
            QualificationStage.VERIFICATION,
            AssessmentState.PASSED,
            evidence_ids=(failing.evidence_id,),
            review_ids=("measure-review.verification.engineering",),
            expires_at=EXPIRY,
        )

    no_review = _verification().model_copy(
        update={"evidence_id": "measure-evidence.verification.no-review"}
    )
    retained = pipeline.append_evidence(
        "owner.research",
        "owner.research.operator",
        retained.measure_qualification_id,
        MeasureQualificationEvidenceAppend(
            expected_revision=retained.revision,
            evidence=(no_review,),
        ),
    )
    with pytest.raises(MeasureQualificationTransitionError, match="lacks supporting review"):
        _transition(
            pipeline,
            retained,
            QualificationStage.VERIFICATION,
            AssessmentState.PASSED,
            evidence_ids=(no_review.evidence_id,),
            expires_at=EXPIRY,
        )


def test_active_stage_rejects_elapsed_expiry_and_unresolved_adverse_evidence(
    db: Session,
) -> None:
    clock = Clock()
    pipeline, created = _create_pipeline(db, clock)
    retained = pipeline.append_evidence(
        "owner.research",
        "owner.research.operator",
        created.measure_qualification_id,
        MeasureQualificationEvidenceAppend(
            expected_revision=created.revision,
            evidence=(_verification(), _negative()),
            reviews=(_review(),),
        ),
    )
    started = _transition(
        pipeline,
        retained,
        QualificationStage.VERIFICATION,
        AssessmentState.IN_PROGRESS,
    )
    with pytest.raises(MeasureQualificationTransitionError, match="future expiry"):
        _transition(
            pipeline,
            started,
            QualificationStage.VERIFICATION,
            AssessmentState.PASSED,
            evidence_ids=("measure-evidence.verification.positive",),
            review_ids=("measure-review.verification.engineering",),
            expires_at=NOW,
        )
    with pytest.raises(MeasureQualificationTransitionError, match="unresolved negative"):
        _transition(
            pipeline,
            started,
            QualificationStage.VERIFICATION,
            AssessmentState.PASSED,
            evidence_ids=("measure-evidence.verification.positive",),
            review_ids=("measure-review.verification.engineering",),
            expires_at=EXPIRY,
        )


def test_active_failed_and_suspended_states_require_matching_evidence(db: Session) -> None:
    clock = Clock()
    pipeline, created = _create_pipeline(db, clock)
    retained = _append_verification(pipeline, created)
    started = _transition(
        pipeline,
        retained,
        QualificationStage.VERIFICATION,
        AssessmentState.IN_PROGRESS,
    )
    with pytest.raises(MeasureQualificationTransitionError, match="positive evidence"):
        _transition(
            pipeline,
            started,
            QualificationStage.VERIFICATION,
            AssessmentState.PASSED,
            evidence_ids=(),
            review_ids=("measure-review.verification.engineering",),
            expires_at=EXPIRY,
        )
    with pytest.raises(MeasureQualificationTransitionError, match="negative evidence"):
        _transition(
            pipeline,
            started,
            QualificationStage.VERIFICATION,
            AssessmentState.FAILED,
            evidence_ids=("measure-evidence.verification.positive",),
            limitations=("Prespecified result did not pass",),
        )
    passed = _transition(
        pipeline,
        started,
        QualificationStage.VERIFICATION,
        AssessmentState.PASSED,
        evidence_ids=("measure-evidence.verification.positive",),
        review_ids=("measure-review.verification.engineering",),
        expires_at=EXPIRY,
    )
    with pytest.raises(MeasureQualificationTransitionError, match="negative or inconclusive"):
        _transition(
            pipeline,
            passed,
            QualificationStage.VERIFICATION,
            AssessmentState.SUSPENDED,
            evidence_ids=("measure-evidence.verification.positive",),
        )


def test_opposing_review_and_same_reviewer_clinical_roles_fail_closed(db: Session) -> None:
    clock = Clock()
    pipeline, created = _create_pipeline(db, clock)
    opposing = _review().model_copy(
        update={
            "review_id": "measure-review.verification.opposing",
            "reviewer_id": "reviewer.engineering.opposing",
            "decision": ReviewDecision.OPPOSE,
        }
    )
    retained = pipeline.append_evidence(
        "owner.research",
        "owner.research.operator",
        created.measure_qualification_id,
        MeasureQualificationEvidenceAppend(
            expected_revision=created.revision,
            evidence=(_verification(),),
            reviews=(_review(), opposing),
        ),
    )
    started = _transition(
        pipeline,
        retained,
        QualificationStage.VERIFICATION,
        AssessmentState.IN_PROGRESS,
    )
    with pytest.raises(MeasureQualificationTransitionError, match="opposing or inconclusive"):
        _transition(
            pipeline,
            started,
            QualificationStage.VERIFICATION,
            AssessmentState.PASSED,
            evidence_ids=("measure-evidence.verification.positive",),
            review_ids=(
                "measure-review.verification.engineering",
                "measure-review.verification.opposing",
            ),
            expires_at=EXPIRY,
        )

    analytical = _pass_analytical(
        pipeline,
        _transition(
            pipeline,
            started,
            QualificationStage.VERIFICATION,
            AssessmentState.PASSED,
            evidence_ids=("measure-evidence.verification.positive",),
            review_ids=("measure-review.verification.engineering",),
            expires_at=EXPIRY,
        ),
    )
    clinical = _verification().model_copy(
        update={
            "evidence_id": "measure-evidence.clinical.synthetic",
            "stage": QualificationStage.CLINICAL_VALIDATION,
            "metrics": (
                MetricCriterion(
                    kind=MetricKind.CONSTRUCT_VALIDITY,
                    estimate=0.9,
                    unit="fraction",
                    acceptance_minimum=0.8,
                    method="Synthetic guard-contract evaluation",
                ),
                MetricCriterion(
                    kind=MetricKind.RESPONSIVENESS,
                    estimate=0.85,
                    unit="fraction",
                    acceptance_minimum=0.8,
                    method="Synthetic guard-contract evaluation",
                ),
            ),
            "study_registration_ref": "registry:study:synthetic-guard",
            "ethics_or_regulatory_ref": "registry:ethics:synthetic-guard",
        }
    )
    clinical_review = _review().model_copy(
        update={
            "review_id": "measure-review.clinical.synthetic",
            "stage": QualificationStage.CLINICAL_VALIDATION,
            "reviewer_id": "reviewer.same.synthetic",
            "role": ReviewRole.CLINICAL,
        }
    )
    statistical_review = clinical_review.model_copy(
        update={
            "review_id": "measure-review.statistical.synthetic",
            "role": ReviewRole.STATISTICAL,
        }
    )
    retained = pipeline.append_evidence(
        "owner.research",
        "owner.research.operator",
        analytical.measure_qualification_id,
        MeasureQualificationEvidenceAppend(
            expected_revision=analytical.revision,
            evidence=(clinical,),
            reviews=(clinical_review, statistical_review),
        ),
    )
    started = _transition(
        pipeline,
        retained,
        QualificationStage.CLINICAL_VALIDATION,
        AssessmentState.IN_PROGRESS,
    )
    with pytest.raises(MeasureQualificationTransitionError, match="must be distinct"):
        _transition(
            pipeline,
            started,
            QualificationStage.CLINICAL_VALIDATION,
            AssessmentState.PASSED,
            evidence_ids=(clinical.evidence_id,),
            review_ids=(clinical_review.review_id, statistical_review.review_id),
            expires_at=EXPIRY,
        )


def test_negative_evidence_suspends_active_stage_and_downstream(db: Session) -> None:
    clock = Clock()
    pipeline, created = _create_pipeline(db, clock)
    analytical = _pass_analytical(pipeline, _pass_verification(pipeline, created))
    suspended = pipeline.append_evidence(
        "owner.research",
        "owner.research.operator",
        analytical.measure_qualification_id,
        MeasureQualificationEvidenceAppend(
            expected_revision=analytical.revision,
            evidence=(_negative(),),
        ),
    )
    assert suspended.stages[0].state is AssessmentState.SUSPENDED
    assert suspended.stages[1].state is AssessmentState.SUSPENDED
    assert "Upstream stage is not current" in suspended.stages[1].limitations


def test_failed_and_inconclusive_states_require_matching_evidence(db: Session) -> None:
    clock = Clock()
    pipeline, created = _create_pipeline(db, clock)
    retained = pipeline.append_evidence(
        "owner.research",
        "owner.research.operator",
        created.measure_qualification_id,
        MeasureQualificationEvidenceAppend(
            expected_revision=1,
            evidence=(_negative(),),
        ),
    )
    started = _transition(
        pipeline,
        retained,
        QualificationStage.VERIFICATION,
        AssessmentState.IN_PROGRESS,
    )
    failed = _transition(
        pipeline,
        started,
        QualificationStage.VERIFICATION,
        AssessmentState.FAILED,
        evidence_ids=("measure-evidence.verification.negative",),
        limitations=("Prespecified accuracy failed",),
    )
    assert failed.stages[0].state is AssessmentState.FAILED
    restarted = _transition(
        pipeline,
        failed,
        QualificationStage.VERIFICATION,
        AssessmentState.IN_PROGRESS,
    )
    with pytest.raises(MeasureQualificationTransitionError, match="inconclusive evidence"):
        _transition(
            pipeline,
            restarted,
            QualificationStage.VERIFICATION,
            AssessmentState.INCONCLUSIVE,
            evidence_ids=("measure-evidence.verification.negative",),
            limitations=("Uncertain",),
        )


def test_duplicate_stale_and_cross_stage_references_fail_closed(db: Session) -> None:
    clock = Clock()
    pipeline, created = _create_pipeline(db, clock)
    retained = _append_verification(pipeline, created)
    with pytest.raises(MeasureQualificationConflictError, match="evidence id"):
        _append_verification(pipeline, retained)
    duplicate_review = _review().model_copy(update={"review_id": "review.extra"})
    reviewed = pipeline.append_evidence(
        "owner.research",
        "owner.research.operator",
        retained.measure_qualification_id,
        MeasureQualificationEvidenceAppend(
            expected_revision=retained.revision,
            reviews=(duplicate_review,),
        ),
    )
    with pytest.raises(MeasureQualificationConflictError, match="review id"):
        pipeline.append_evidence(
            "owner.research",
            "owner.research.operator",
            reviewed.measure_qualification_id,
            MeasureQualificationEvidenceAppend(
                expected_revision=reviewed.revision,
                reviews=(duplicate_review,),
            ),
        )
    with pytest.raises(MeasureQualificationConflictError, match="expected revision"):
        pipeline.transition(
            "owner.research",
            "owner.research.operator",
            reviewed.measure_qualification_id,
            StageTransitionRequest(
                expected_revision=retained.revision,
                stage=QualificationStage.VERIFICATION,
                target_state=AssessmentState.IN_PROGRESS,
            ),
        )


def test_unknown_and_cross_stage_transition_references_fail_closed(db: Session) -> None:
    clock = Clock()
    pipeline, created = _create_pipeline(db, clock)
    retained = _append_verification(pipeline, created)
    started = _transition(
        pipeline,
        retained,
        QualificationStage.VERIFICATION,
        AssessmentState.IN_PROGRESS,
    )
    with pytest.raises(MeasureQualificationTransitionError, match="unknown evidence"):
        _transition(
            pipeline,
            started,
            QualificationStage.VERIFICATION,
            AssessmentState.PASSED,
            evidence_ids=("evidence.absent",),
            review_ids=("measure-review.verification.engineering",),
            expires_at=EXPIRY,
        )
    analytical = _analytical()
    analytical_review = _review("analytical_review")
    retained = pipeline.append_evidence(
        "owner.research",
        "owner.research.operator",
        started.measure_qualification_id,
        MeasureQualificationEvidenceAppend(
            expected_revision=started.revision,
            evidence=(analytical,),
            reviews=(analytical_review,),
        ),
    )
    with pytest.raises(MeasureQualificationTransitionError, match="another stage"):
        _transition(
            pipeline,
            retained,
            QualificationStage.VERIFICATION,
            AssessmentState.PASSED,
            evidence_ids=(analytical.evidence_id,),
            expires_at=EXPIRY,
        )
    with pytest.raises(MeasureQualificationTransitionError, match="unknown review"):
        _transition(
            pipeline,
            retained,
            QualificationStage.VERIFICATION,
            AssessmentState.PASSED,
            evidence_ids=("measure-evidence.verification.positive",),
            review_ids=("review.absent",),
            expires_at=EXPIRY,
        )
    with pytest.raises(MeasureQualificationTransitionError, match="another stage"):
        _transition(
            pipeline,
            retained,
            QualificationStage.VERIFICATION,
            AssessmentState.PASSED,
            evidence_ids=("measure-evidence.verification.positive",),
            review_ids=(analytical_review.review_id,),
            expires_at=EXPIRY,
        )


def test_stage_expiry_is_materialized_and_audited(db: Session) -> None:
    clock = Clock()
    pipeline, created = _create_pipeline(db, clock)
    passed = _pass_verification(pipeline, created)
    clock.value = EXPIRY + timedelta(seconds=1)
    expired = pipeline.get("owner.research", passed.measure_qualification_id)
    assert expired.revision == passed.revision + 1
    assert expired.operator_id == "system.expiry"
    assert expired.stages[0].state is AssessmentState.EXPIRED
    assert expired.stages[0].expires_at == EXPIRY


def test_history_detects_invalid_json_row_digest_sequence_and_predecessor(db: Session) -> None:
    clock = Clock()
    pipeline, created = _create_pipeline(db, clock)
    db.execute(
        update(MeasureQualificationRevisionRecord)
        .where(
            MeasureQualificationRevisionRecord.measure_qualification_id
            == created.measure_qualification_id
        )
        .values(revision_json="{invalid")
    )
    db.commit()
    with pytest.raises(MeasureQualificationIntegrityError, match="is invalid"):
        pipeline.get("owner.research", created.measure_qualification_id)


def test_history_detects_row_digest_mismatch(db: Session) -> None:
    clock = Clock()
    pipeline, created = _create_pipeline(db, clock)
    db.execute(
        update(MeasureQualificationRevisionRecord)
        .where(
            MeasureQualificationRevisionRecord.measure_qualification_id
            == created.measure_qualification_id
        )
        .values(revision_sha256="f" * 64)
    )
    db.commit()
    with pytest.raises(MeasureQualificationIntegrityError, match="differs from its row"):
        pipeline.history("owner.research", created.measure_qualification_id)


def test_history_detects_incomplete_revision_sequence(db: Session) -> None:
    clock = Clock()
    pipeline, created = _create_pipeline(db, clock)
    retained = _append_verification(pipeline, created)
    db.execute(
        delete(MeasureQualificationRevisionRecord).where(
            MeasureQualificationRevisionRecord.measure_qualification_id
            == created.measure_qualification_id,
            MeasureQualificationRevisionRecord.revision == 1,
        )
    )
    db.commit()
    with pytest.raises(MeasureQualificationIntegrityError, match="sequence is incomplete"):
        pipeline.history("owner.research", retained.measure_qualification_id)


def test_history_detects_invalid_predecessor_digest(db: Session) -> None:
    clock = Clock()
    pipeline, created = _create_pipeline(db, clock)
    retained = _append_verification(pipeline, created)
    damaged = retained.model_copy(
        update={"previous_revision_sha256": "f" * 64, "revision_sha256": "0" * 64}
    )
    damaged = damaged.model_copy(update={"revision_sha256": measure_qualification_digest(damaged)})
    db.execute(
        update(MeasureQualificationRevisionRecord)
        .where(
            MeasureQualificationRevisionRecord.measure_qualification_id
            == retained.measure_qualification_id,
            MeasureQualificationRevisionRecord.revision == retained.revision,
        )
        .values(
            revision_json=damaged.model_dump_json(by_alias=True),
            revision_sha256=damaged.revision_sha256,
        )
    )
    db.commit()
    with pytest.raises(MeasureQualificationIntegrityError, match="predecessor digest"):
        pipeline.history("owner.research", retained.measure_qualification_id)


@pytest.mark.parametrize(
    ("correction", "message"),
    (
        (
            lambda: _verification().model_copy(
                update={
                    "evidence_id": "measure-evidence.correction.unknown",
                    "resolves_evidence_ids": ("measure-evidence.unknown",),
                }
            ),
            "resolves unknown evidence",
        ),
        (
            lambda: _analytical().model_copy(
                update={
                    "evidence_id": "measure-evidence.correction.cross-stage",
                    "observed_at": _negative().observed_at + timedelta(hours=1),
                    "resolves_evidence_ids": (_negative().evidence_id,),
                }
            ),
            "resolve another stage",
        ),
        (
            lambda: _verification().model_copy(
                update={
                    "evidence_id": "measure-evidence.correction.positive",
                    "observed_at": _verification().observed_at + timedelta(hours=1),
                    "resolves_evidence_ids": (_verification().evidence_id,),
                }
            ),
            "positive evidence cannot be resolved",
        ),
        (
            lambda: _verification().model_copy(
                update={
                    "evidence_id": "measure-evidence.correction.predates",
                    "resolves_evidence_ids": (_negative().evidence_id,),
                }
            ),
            "predates resolved evidence",
        ),
    ),
)
def test_corrections_fail_closed_on_invalid_resolution_graph(
    db: Session,
    correction: Any,
    message: str,
) -> None:
    clock = Clock()
    pipeline, created = _create_pipeline(db, clock)
    item = correction()
    prior = (
        _verification()
        if item.resolves_evidence_ids == (_verification().evidence_id,)
        else _negative()
    )
    evidence = (
        (prior, item) if item.resolves_evidence_ids != ("measure-evidence.unknown",) else (item,)
    )
    with pytest.raises(MeasureQualificationTransitionError, match=message):
        pipeline.append_evidence(
            "owner.research",
            "owner.research.operator",
            created.measure_qualification_id,
            MeasureQualificationEvidenceAppend(
                expected_revision=created.revision,
                evidence=evidence,
            ),
        )


def test_valid_positive_correction_resolves_retained_adverse_evidence(db: Session) -> None:
    clock = Clock()
    pipeline, created = _create_pipeline(db, clock)
    retained = pipeline.append_evidence(
        "owner.research",
        "owner.research.operator",
        created.measure_qualification_id,
        MeasureQualificationEvidenceAppend(
            expected_revision=created.revision,
            evidence=(_negative(),),
        ),
    )
    correction = _verification().model_copy(
        update={
            "evidence_id": "measure-evidence.verification.correction",
            "observed_at": _negative().observed_at + timedelta(hours=1),
            "resolves_evidence_ids": (_negative().evidence_id,),
        }
    )
    corrected = pipeline.append_evidence(
        "owner.research",
        "owner.research.operator",
        retained.measure_qualification_id,
        MeasureQualificationEvidenceAppend(
            expected_revision=retained.revision,
            evidence=(correction,),
        ),
    )
    assert corrected.evidence[-1].resolves_evidence_ids == (_negative().evidence_id,)


def test_real_unique_constraint_collision_becomes_conflict(db: Session) -> None:
    clock = Clock()
    base = _create_base(db, clock)
    request = deepcopy(_examples()["create_request"])
    request["base_claim_sha256"] = base.claim_sha256

    def insert_collision(session: Session, *_args: Any) -> None:
        pending = next(
            item for item in session.new if isinstance(item, MeasureQualificationRevisionRecord)
        )
        session.connection().execute(
            insert(MeasureQualificationRevisionRecord).values(
                owner_id=pending.owner_id,
                measure_qualification_id=pending.measure_qualification_id,
                revision=pending.revision,
                qualification_id=pending.qualification_id,
                context_of_use=pending.context_of_use,
                revision_sha256=pending.revision_sha256,
                revision_json=pending.revision_json,
                created_at=pending.created_at,
            )
        )

    event.listen(db, "before_flush", insert_collision, once=True)
    with pytest.raises(MeasureQualificationConflictError, match="concurrent"):
        MeasureQualificationPipeline(db, now=clock).create(
            "owner.research",
            "owner.research.operator",
            MeasureQualificationCreate.model_validate(request),
        )
    assert MeasureQualificationPipeline(db, now=clock).list("owner.research") == ()
