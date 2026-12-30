# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Qualification Policy
"""Lifecycle, evidence and optimistic-version policy for qualification claims."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime

from fluctara.contracts.measure_qualification import (
    AssessmentState,
    EligibleReview,
    MeasureQualificationRevision,
    QualificationEvidenceResult,
    QualificationStage,
    ReviewDecision,
    ReviewRole,
    StageAssessment,
    StageTransitionRequest,
    required_metric_kinds,
)
from fluctara.contracts.measure_qualification import (
    QualificationEvidence as MeasureQualificationEvidence,
)
from fluctara.contracts.qualification import (
    EvidenceKind,
    EvidenceResult,
    QualificationClaim,
    QualificationEvidence,
    QualificationStatus,
)


class QualificationNotFoundError(LookupError):
    """Qualification is absent or belongs to another owner."""


class QualificationConflictError(RuntimeError):
    """Optimistic version, identifier or immutable-content conflict."""


class QualificationTransitionError(RuntimeError):
    """Requested status change violates qualification safety rules."""


TRANSITIONS: dict[QualificationStatus, frozenset[QualificationStatus]] = {
    QualificationStatus.DRAFT: frozenset(
        {
            QualificationStatus.UNDER_REVIEW,
            QualificationStatus.REJECTED,
            QualificationStatus.REVOKED,
        }
    ),
    QualificationStatus.UNDER_REVIEW: frozenset(
        {
            QualificationStatus.QUALIFIED,
            QualificationStatus.LIMITED,
            QualificationStatus.REJECTED,
            QualificationStatus.SUSPENDED,
            QualificationStatus.REVOKED,
            QualificationStatus.EXPIRED,
        }
    ),
    QualificationStatus.QUALIFIED: frozenset(
        {
            QualificationStatus.LIMITED,
            QualificationStatus.SUSPENDED,
            QualificationStatus.REVOKED,
            QualificationStatus.EXPIRED,
        }
    ),
    QualificationStatus.LIMITED: frozenset(
        {
            QualificationStatus.QUALIFIED,
            QualificationStatus.SUSPENDED,
            QualificationStatus.REVOKED,
            QualificationStatus.EXPIRED,
        }
    ),
    QualificationStatus.SUSPENDED: frozenset(
        {
            QualificationStatus.UNDER_REVIEW,
            QualificationStatus.REVOKED,
            QualificationStatus.EXPIRED,
        }
    ),
    QualificationStatus.REJECTED: frozenset(
        {QualificationStatus.UNDER_REVIEW, QualificationStatus.REVOKED}
    ),
    QualificationStatus.EXPIRED: frozenset(
        {QualificationStatus.UNDER_REVIEW, QualificationStatus.REVOKED}
    ),
    QualificationStatus.REVOKED: frozenset(),
}

ACTIVE_STATUSES = frozenset({QualificationStatus.QUALIFIED, QualificationStatus.LIMITED})
REVIEW_OR_ACTIVE_STATUSES = frozenset(
    {
        QualificationStatus.UNDER_REVIEW,
        QualificationStatus.QUALIFIED,
        QualificationStatus.LIMITED,
    }
)

MEASURE_ACTIVE_STATES = frozenset({AssessmentState.PASSED, AssessmentState.LIMITED})
MEASURE_TRANSITIONS: dict[AssessmentState, frozenset[AssessmentState]] = {
    AssessmentState.NOT_EVALUATED: frozenset(
        {AssessmentState.PLANNED, AssessmentState.IN_PROGRESS, AssessmentState.WITHDRAWN}
    ),
    AssessmentState.PLANNED: frozenset({AssessmentState.IN_PROGRESS, AssessmentState.WITHDRAWN}),
    AssessmentState.IN_PROGRESS: frozenset(
        {
            AssessmentState.PASSED,
            AssessmentState.LIMITED,
            AssessmentState.FAILED,
            AssessmentState.INCONCLUSIVE,
            AssessmentState.WITHDRAWN,
        }
    ),
    AssessmentState.PASSED: frozenset(
        {
            AssessmentState.LIMITED,
            AssessmentState.SUSPENDED,
            AssessmentState.WITHDRAWN,
        }
    ),
    AssessmentState.LIMITED: frozenset(
        {
            AssessmentState.PASSED,
            AssessmentState.SUSPENDED,
            AssessmentState.WITHDRAWN,
        }
    ),
    AssessmentState.FAILED: frozenset(
        {AssessmentState.PLANNED, AssessmentState.IN_PROGRESS, AssessmentState.WITHDRAWN}
    ),
    AssessmentState.INCONCLUSIVE: frozenset(
        {AssessmentState.PLANNED, AssessmentState.IN_PROGRESS, AssessmentState.WITHDRAWN}
    ),
    AssessmentState.SUSPENDED: frozenset(
        {
            AssessmentState.IN_PROGRESS,
            AssessmentState.WITHDRAWN,
        }
    ),
    AssessmentState.EXPIRED: frozenset(
        {AssessmentState.PLANNED, AssessmentState.IN_PROGRESS, AssessmentState.WITHDRAWN}
    ),
    AssessmentState.WITHDRAWN: frozenset(),
}


def expect_version(claim: QualificationClaim, expected: int) -> None:
    """Reject a stale optimistic mutation."""
    if claim.version != expected:
        raise QualificationConflictError(
            f"expected version {expected}, current version is {claim.version}"
        )


def has_current_positive(
    evidence: Iterable[QualificationEvidence],
    *,
    now: datetime,
) -> bool:
    """Return whether retained evidence contains a current positive result."""
    return any(
        item.result is EvidenceResult.POSITIVE
        and (item.expires_at is None or item.expires_at > now)
        for item in evidence
    )


def unresolved_harm(
    evidence: Iterable[QualificationEvidence],
    *,
    now: datetime,
) -> set[str]:
    """Return retained negative/adverse evidence not resolved by current correction."""
    items = tuple(evidence)
    harmful = {
        item.evidence_id
        for item in items
        if item.result is EvidenceResult.NEGATIVE
        or item.kind in {EvidenceKind.NEGATIVE_RESULT, EvidenceKind.ADVERSE_EVENT}
    }
    resolved = {
        evidence_id
        for item in items
        if item.kind is EvidenceKind.CORRECTIVE_ACTION
        and item.result is EvidenceResult.POSITIVE
        and (item.expires_at is None or item.expires_at > now)
        for evidence_id in item.resolves_evidence_ids
    }
    return harmful - resolved


def validate_resolutions(evidence: Iterable[QualificationEvidence]) -> None:
    """Require corrective evidence to follow and reference retained harm."""
    items = tuple(evidence)
    by_id = {item.evidence_id: item for item in items}
    for item in items:
        unknown = set(item.resolves_evidence_ids) - by_id.keys()
        if unknown:
            raise QualificationTransitionError(
                f"corrective evidence references unknown evidence: {sorted(unknown)[0]}"
            )
        for resolved_id in item.resolves_evidence_ids:
            resolved = by_id[resolved_id]
            if resolved.result is not EvidenceResult.NEGATIVE and resolved.kind not in {
                EvidenceKind.NEGATIVE_RESULT,
                EvidenceKind.ADVERSE_EVENT,
            }:
                raise QualificationTransitionError(
                    f"corrective evidence cannot resolve non-harmful evidence: {resolved_id}"
                )
            if item.observed_at < resolved.observed_at:
                raise QualificationTransitionError(
                    f"corrective evidence predates resolved evidence: {resolved_id}"
                )


def resolve_measure_evidence(
    evidence: dict[str, MeasureQualificationEvidence],
    stage: QualificationStage,
    evidence_ids: tuple[str, ...],
) -> tuple[MeasureQualificationEvidence, ...]:
    """Resolve exact same-stage measure evidence references."""
    missing = set(evidence_ids) - evidence.keys()
    if missing:
        raise QualificationTransitionError(
            f"transition references unknown evidence: {sorted(missing)[0]}"
        )
    selected = tuple(evidence[item_id] for item_id in evidence_ids)
    if any(item.stage is not stage for item in selected):
        raise QualificationTransitionError("transition evidence belongs to another stage")
    return selected


def resolve_measure_reviews(
    reviews: dict[str, EligibleReview],
    stage: QualificationStage,
    review_ids: tuple[str, ...],
) -> tuple[EligibleReview, ...]:
    """Resolve exact same-stage eligible review references."""
    missing = set(review_ids) - reviews.keys()
    if missing:
        raise QualificationTransitionError(
            f"transition references unknown review: {sorted(missing)[0]}"
        )
    selected = tuple(reviews[item_id] for item_id in review_ids)
    if any(item.stage is not stage for item in selected):
        raise QualificationTransitionError("transition review belongs to another stage")
    return selected


def validate_measure_resolutions(
    evidence: tuple[MeasureQualificationEvidence, ...],
) -> None:
    """Require corrective measure evidence to follow same-stage adverse evidence."""
    by_id = {item.evidence_id: item for item in evidence}
    for item in evidence:
        missing = set(item.resolves_evidence_ids) - by_id.keys()
        if missing:
            raise QualificationTransitionError(
                f"evidence resolves unknown evidence: {sorted(missing)[0]}"
            )
        for resolved_id in item.resolves_evidence_ids:
            resolved = by_id[resolved_id]
            if resolved.stage is not item.stage:
                raise QualificationTransitionError("evidence cannot resolve another stage")
            if resolved.result is QualificationEvidenceResult.POSITIVE:
                raise QualificationTransitionError(
                    "positive evidence cannot be resolved as adverse"
                )
            if item.observed_at < resolved.observed_at:
                raise QualificationTransitionError("corrective evidence predates resolved evidence")


def _current_positive(item: MeasureQualificationEvidence, now: datetime) -> bool:
    """Count positive support only before its optional deadline."""
    return item.result is QualificationEvidenceResult.POSITIVE and (
        item.expires_at is None or item.expires_at > now
    )


def unresolved_measure_adverse(
    evidence: Iterable[MeasureQualificationEvidence],
    stage: QualificationStage,
    *,
    now: datetime | None = None,
) -> set[str]:
    """Keep adverse evidence blocking unless a current same-stage correction covers it.

    A correction is current before its deadline at ``now``, by default the present moment.
    """
    at = datetime.now(UTC) if now is None else now
    items = tuple(item for item in evidence if item.stage is stage)
    adverse = {
        item.evidence_id
        for item in items
        if item.result is not QualificationEvidenceResult.POSITIVE
    }
    resolved = {
        resolved_id
        for item in items
        if _current_positive(item, at)
        for resolved_id in item.resolves_evidence_ids
    }
    return adverse - resolved


def _suspended_stage(stage: StageAssessment, reason: str) -> StageAssessment:
    """Preserve every operator limitation, even when the 64 entries are already full."""
    limits = stage.limitations
    if len(limits) < 64 and reason not in limits:
        limits = (*limits, reason)
    return StageAssessment(
        stage=stage.stage,
        state=AssessmentState.SUSPENDED,
        evidence_ids=stage.evidence_ids,
        review_ids=stage.review_ids,
        limitations=limits,
    )


def suspend_measure_downstream(
    stages: list[StageAssessment],
    changed_stage: QualificationStage,
) -> None:
    """Suspend active downstream stages when their prerequisite is not current."""
    start = list(QualificationStage).index(changed_stage) + 1
    for position in range(start, len(stages)):
        stage = stages[position]
        if stage.state in MEASURE_ACTIVE_STATES:
            stages[position] = _suspended_stage(stage, "Upstream stage is not current")


def validate_measure_transition(
    current: MeasureQualificationRevision,
    request: StageTransitionRequest,
    evidence: tuple[MeasureQualificationEvidence, ...],
    reviews: tuple[EligibleReview, ...],
    *,
    now: datetime,
) -> None:
    """Validate one independent measure-stage decision against retained evidence."""
    target = request.target_state
    if target in MEASURE_ACTIVE_STATES:
        if request.expires_at is None or request.expires_at <= now:
            raise QualificationTransitionError("active stage requires a future expiry")
        _require_measure_prerequisite(current, request.stage)
        reason = _measure_evidence_error(request.stage, evidence, current.evidence, now)
        if reason is not None:
            raise QualificationTransitionError(reason)
        _require_measure_reviews(request.stage, reviews)
    elif target is AssessmentState.FAILED and not any(
        item.result is QualificationEvidenceResult.NEGATIVE for item in evidence
    ):
        raise QualificationTransitionError("failed state requires negative evidence")
    elif target is AssessmentState.INCONCLUSIVE and not any(
        item.result is QualificationEvidenceResult.INCONCLUSIVE for item in evidence
    ):
        raise QualificationTransitionError("inconclusive state requires inconclusive evidence")
    elif target is AssessmentState.SUSPENDED and not any(
        item.result is not QualificationEvidenceResult.POSITIVE for item in evidence
    ):
        raise QualificationTransitionError(
            "suspended state requires negative or inconclusive evidence"
        )


def _require_measure_prerequisite(
    current: MeasureQualificationRevision,
    stage: QualificationStage,
) -> None:
    if stage is QualificationStage.VERIFICATION:
        return
    predecessor = (
        QualificationStage.VERIFICATION
        if stage is QualificationStage.ANALYTICAL_VALIDATION
        else QualificationStage.ANALYTICAL_VALIDATION
    )
    assessment = current.stages[list(QualificationStage).index(predecessor)]
    if assessment.state not in MEASURE_ACTIVE_STATES:
        raise QualificationTransitionError(f"{stage.value} requires current {predecessor.value}")


def _measure_evidence_error(
    stage: QualificationStage,
    cited: tuple[MeasureQualificationEvidence, ...],
    retained: tuple[MeasureQualificationEvidence, ...],
    now: datetime,
) -> str | None:
    """Check the cited metrics and all retained adverse results at one decision instant."""
    current = tuple(item for item in cited if _current_positive(item, now))
    if not current:
        return "active stage requires current positive evidence"
    metrics = [metric for item in current for metric in item.metrics]
    missing = required_metric_kinds(stage) - {metric.kind for metric in metrics}
    if missing:
        return f"active stage lacks required metric: {min(item.value for item in missing)}"
    failed = [metric.kind.value for metric in metrics if not metric.meets_acceptance()]
    if failed:
        return f"metric does not meet acceptance: {min(failed)}"
    if unresolved_measure_adverse(retained, stage, now=now):
        return "unresolved negative or inconclusive evidence blocks active state"
    return None


def current_measure_stages(
    current: MeasureQualificationRevision, *, now: datetime
) -> tuple[StageAssessment, ...]:
    """Apply stage and evidence deadlines in prerequisite order, without editing history."""
    stages = list(current.stages)
    by_id = {item.evidence_id: item for item in current.evidence}
    # Read the original deadlines even if an upstream stage has just suspended this one.
    for position, stage in enumerate(current.stages):
        if stage.state not in MEASURE_ACTIVE_STATES:
            continue
        if stage.expires_at is not None and stage.expires_at <= now:
            stages[position] = stage.model_copy(update={"state": AssessmentState.EXPIRED})
        elif stages[position].state is AssessmentState.SUSPENDED:
            continue
        else:
            cited = tuple(by_id[key] for key in stage.evidence_ids)
            reason = _measure_evidence_error(stage.stage, cited, current.evidence, now)
            if reason is None:
                continue
            stages[position] = _suspended_stage(stage, reason)
        suspend_measure_downstream(stages, stage.stage)
    return tuple(stages)


def _require_measure_reviews(
    stage: QualificationStage,
    reviews: tuple[EligibleReview, ...],
) -> None:
    required = {
        QualificationStage.VERIFICATION: {ReviewRole.ENGINEERING},
        QualificationStage.ANALYTICAL_VALIDATION: {ReviewRole.ANALYTICAL},
        QualificationStage.CLINICAL_VALIDATION: {
            ReviewRole.CLINICAL,
            ReviewRole.STATISTICAL,
        },
    }[stage]
    supported = {review.role for review in reviews if review.decision is ReviewDecision.SUPPORT}
    missing = required - supported
    if missing:
        raise QualificationTransitionError(
            f"active stage lacks supporting review: {sorted(item.value for item in missing)[0]}"
        )
    selected = tuple(review for review in reviews if review.role in required)
    if any(review.decision is not ReviewDecision.SUPPORT for review in selected):
        raise QualificationTransitionError(
            "active stage cannot cite opposing or inconclusive review"
        )
    if stage is QualificationStage.CLINICAL_VALIDATION and len(
        {review.reviewer_id for review in selected}
    ) < len(required):
        raise QualificationTransitionError("clinical and statistical reviewers must be distinct")
