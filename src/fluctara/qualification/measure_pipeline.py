# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Measure Qualification Pipeline
"""Immutable independent-stage qualification evidence and transitions."""

from __future__ import annotations

import builtins
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.contracts.measure_qualification import (
    AssessmentState,
    EligibleReview,
    MeasureQualificationCreate,
    MeasureQualificationEvidenceAppend,
    MeasureQualificationRevision,
    QualificationEvidence,
    QualificationEvidenceResult,
    QualificationStage,
    StageAssessment,
    StageTransitionRequest,
    build_measure_qualification_revision,
)
from fluctara.db.models import MeasureQualificationRevisionRecord
from fluctara.qualification.policy import (
    MEASURE_ACTIVE_STATES,
    MEASURE_TRANSITIONS,
    QualificationNotFoundError,
    QualificationTransitionError,
    resolve_measure_evidence,
    resolve_measure_reviews,
    suspend_measure_downstream,
    validate_measure_resolutions,
    validate_measure_transition,
)
from fluctara.qualification.registry import QualificationRegistry


class MeasureQualificationNotFoundError(LookupError):
    """Measure qualification is absent or belongs to another owner."""


class MeasureQualificationConflictError(RuntimeError):
    """Identifier, revision or immutable-content conflict."""


class MeasureQualificationTransitionError(RuntimeError):
    """Stage mutation violates evidence or dependency policy."""


class MeasureQualificationIntegrityError(RuntimeError):
    """Persisted revision content or predecessor chain is invalid."""


class MeasureQualificationPipeline:
    """Relational owner-scoped aggregate with independent V3 stage states."""

    _LOCK_COUNT = 64
    _locks = tuple(threading.RLock() for _ in range(_LOCK_COUNT))

    def __init__(
        self,
        db: Session,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """Configure persistence and timestamps for qualification stages."""
        self._db = db
        self._now = now or (lambda: datetime.now(UTC))

    def _lock(self, owner_id: str, measure_qualification_id: str) -> threading.RLock:
        key = f"{owner_id}:{measure_qualification_id}"
        return self._locks[hash(key) % self._LOCK_COUNT]

    def create(
        self,
        owner_id: str,
        operator_id: str,
        request: MeasureQualificationCreate,
    ) -> MeasureQualificationRevision:
        """Create revision one against one exact immutable base claim."""
        try:
            base = QualificationRegistry(self._db, now=self._now).get_claim(
                owner_id, request.qualification_id
            )
        except QualificationNotFoundError:
            raise MeasureQualificationNotFoundError("base qualification not found") from None
        if (
            base.version != request.base_claim_version
            or base.claim_sha256 != request.base_claim_sha256
        ):
            raise MeasureQualificationConflictError("base qualification claim does not match")
        if not base.target.measure_ids:
            raise MeasureQualificationTransitionError(
                "measure qualification requires at least one base measure"
            )
        aggregate_id = request.measure_qualification_id or (
            f"measure-qualification-{uuid.uuid4().hex}"
        )
        with self._lock(owner_id, aggregate_id):
            if self._latest_row(owner_id, aggregate_id) is not None:
                raise MeasureQualificationConflictError("measure qualification id already exists")
            stages = tuple(StageAssessment(stage=stage) for stage in QualificationStage)
            revision = build_measure_qualification_revision(
                measure_qualification_id=aggregate_id,
                revision=1,
                qualification_id=base.qualification_id,
                base_claim_version=base.version,
                base_claim_sha256=base.claim_sha256,
                target=base.target,
                context_of_use=request.context_of_use,
                population_context=request.population_context,
                stages=stages,
                evidence=(),
                reviews=(),
                operator_id=operator_id,
                created_at=self._now(),
                previous_revision_sha256=None,
            )
            self._persist(owner_id, revision)
            return revision

    def get(self, owner_id: str, measure_qualification_id: str) -> MeasureQualificationRevision:
        """Return the latest verified revision, materialising stage expiry."""
        with self._lock(owner_id, measure_qualification_id):
            current = self._latest(owner_id, measure_qualification_id)
            return self._expire_if_due(owner_id, current)

    def history(
        self,
        owner_id: str,
        measure_qualification_id: str,
    ) -> tuple[MeasureQualificationRevision, ...]:
        """Return the complete verified immutable revision history."""
        rows = (
            self._db.query(MeasureQualificationRevisionRecord)
            .filter(
                MeasureQualificationRevisionRecord.owner_id == owner_id,
                MeasureQualificationRevisionRecord.measure_qualification_id
                == measure_qualification_id,
            )
            .order_by(MeasureQualificationRevisionRecord.revision)
            .all()
        )
        if not rows:
            raise MeasureQualificationNotFoundError("measure qualification not found")
        revisions = tuple(self._decode(row) for row in rows)
        self._verify_chain(revisions)
        return revisions

    def list(
        self,
        owner_id: str,
        *,
        qualification_id: str | None = None,
        context_of_use: str | None = None,
    ) -> tuple[MeasureQualificationRevision, ...]:
        """List latest owned aggregates by optional base claim and context."""
        latest_versions = (
            self._db.query(
                MeasureQualificationRevisionRecord.measure_qualification_id.label(
                    "measure_qualification_id"
                ),
                func.max(MeasureQualificationRevisionRecord.revision).label("revision"),
            )
            .filter(MeasureQualificationRevisionRecord.owner_id == owner_id)
            .group_by(MeasureQualificationRevisionRecord.measure_qualification_id)
            .subquery()
        )
        query = (
            self._db.query(MeasureQualificationRevisionRecord)
            .join(
                latest_versions,
                (
                    MeasureQualificationRevisionRecord.measure_qualification_id
                    == latest_versions.c.measure_qualification_id
                )
                & (MeasureQualificationRevisionRecord.revision == latest_versions.c.revision),
            )
            .filter(MeasureQualificationRevisionRecord.owner_id == owner_id)
        )
        if qualification_id is not None:
            query = query.filter(
                MeasureQualificationRevisionRecord.qualification_id == qualification_id
            )
        if context_of_use is not None:
            query = query.filter(
                MeasureQualificationRevisionRecord.context_of_use == context_of_use
            )
        rows = query.order_by(MeasureQualificationRevisionRecord.measure_qualification_id).all()
        results: builtins.list[MeasureQualificationRevision] = []
        for row in rows:
            with self._lock(owner_id, row.measure_qualification_id):
                current = self._latest(owner_id, row.measure_qualification_id)
                results.append(self._expire_if_due(owner_id, current))
        return tuple(results)

    def append_evidence(
        self,
        owner_id: str,
        operator_id: str,
        measure_qualification_id: str,
        request: MeasureQualificationEvidenceAppend,
    ) -> MeasureQualificationRevision:
        """Append evidence/reviews and suspend active stages on adverse results."""
        with self._lock(owner_id, measure_qualification_id):
            current = self._expire_if_due(
                owner_id, self._latest(owner_id, measure_qualification_id)
            )
            self._expect_revision(current, request.expected_revision)
            existing_evidence = {item.evidence_id: item for item in current.evidence}
            existing_reviews = {item.review_id: item for item in current.reviews}
            for evidence in request.evidence:
                if evidence.evidence_id in existing_evidence:
                    raise MeasureQualificationConflictError(
                        f"evidence id already retained: {evidence.evidence_id}"
                    )
            for review in request.reviews:
                if review.review_id in existing_reviews:
                    raise MeasureQualificationConflictError(
                        f"review id already retained: {review.review_id}"
                    )
            all_evidence = current.evidence + request.evidence
            reviews = current.reviews + request.reviews
            try:
                validate_measure_resolutions(all_evidence)
            except QualificationTransitionError as exc:
                raise MeasureQualificationTransitionError(str(exc)) from None
            stages = builtins.list(current.stages)
            for item in request.evidence:
                position = builtins.list(QualificationStage).index(item.stage)
                stage = stages[position]
                if (
                    stage.state in MEASURE_ACTIVE_STATES
                    and item.result is not QualificationEvidenceResult.POSITIVE
                ):
                    stages[position] = StageAssessment(
                        stage=item.stage,
                        state=AssessmentState.SUSPENDED,
                        evidence_ids=tuple(sorted(set(stage.evidence_ids + (item.evidence_id,)))),
                        review_ids=stage.review_ids,
                        limitations=tuple(sorted(set(stage.limitations + item.limitations))),
                    )
                    suspend_measure_downstream(stages, item.stage)
            revision = self._next_revision(
                current,
                operator_id=operator_id,
                stages=tuple(stages),
                evidence=all_evidence,
                reviews=reviews,
            )
            self._persist(owner_id, revision)
            return revision

    def transition(
        self,
        owner_id: str,
        operator_id: str,
        measure_qualification_id: str,
        request: StageTransitionRequest,
    ) -> MeasureQualificationRevision:
        """Apply one evidence-bound stage transition and downstream fail-close."""
        with self._lock(owner_id, measure_qualification_id):
            current = self._expire_if_due(
                owner_id, self._latest(owner_id, measure_qualification_id)
            )
            self._expect_revision(current, request.expected_revision)
            position = builtins.list(QualificationStage).index(request.stage)
            existing = current.stages[position]
            if request.target_state not in MEASURE_TRANSITIONS[existing.state]:
                raise MeasureQualificationTransitionError(
                    f"transition {existing.state.value}->{request.target_state.value} "
                    "is not allowed"
                )
            evidence_by_id = {item.evidence_id: item for item in current.evidence}
            reviews_by_id = {item.review_id: item for item in current.reviews}
            try:
                evidence = resolve_measure_evidence(
                    evidence_by_id, request.stage, request.evidence_ids
                )
                reviews = resolve_measure_reviews(reviews_by_id, request.stage, request.review_ids)
                validate_measure_transition(
                    current,
                    request,
                    evidence,
                    reviews,
                    now=self._now(),
                )
            except QualificationTransitionError as exc:
                raise MeasureQualificationTransitionError(str(exc)) from None
            replacement = StageAssessment(
                stage=request.stage,
                state=request.target_state,
                evidence_ids=request.evidence_ids,
                review_ids=request.review_ids,
                expires_at=request.expires_at,
                limitations=request.limitations,
            )
            stages = builtins.list(current.stages)
            stages[position] = replacement
            if request.target_state not in MEASURE_ACTIVE_STATES:
                suspend_measure_downstream(stages, request.stage)
            revision = self._next_revision(
                current,
                operator_id=operator_id,
                stages=tuple(stages),
                evidence=current.evidence,
                reviews=current.reviews,
            )
            self._persist(owner_id, revision)
            return revision

    def verify(self, owner_id: str, measure_qualification_id: str) -> bool:
        """Verify canonical digests and predecessor links."""
        self.history(owner_id, measure_qualification_id)
        return True

    def _expire_if_due(
        self,
        owner_id: str,
        current: MeasureQualificationRevision,
    ) -> MeasureQualificationRevision:
        stages = builtins.list(current.stages)
        changed = False
        for position, stage in enumerate(tuple(stages)):
            if (
                stage.state in MEASURE_ACTIVE_STATES
                and stage.expires_at is not None
                and stage.expires_at <= self._now()
            ):
                stages[position] = StageAssessment(
                    stage=stage.stage,
                    state=AssessmentState.EXPIRED,
                    evidence_ids=stage.evidence_ids,
                    review_ids=stage.review_ids,
                    expires_at=stage.expires_at,
                    limitations=stage.limitations,
                )
                suspend_measure_downstream(stages, stage.stage)
                changed = True
        if not changed:
            return current
        revision = self._next_revision(
            current,
            operator_id="system.expiry",
            stages=tuple(stages),
            evidence=current.evidence,
            reviews=current.reviews,
        )
        self._persist(owner_id, revision)
        return revision

    def _next_revision(
        self,
        current: MeasureQualificationRevision,
        *,
        operator_id: str,
        stages: tuple[StageAssessment, ...],
        evidence: tuple[QualificationEvidence, ...],
        reviews: tuple[EligibleReview, ...],
    ) -> MeasureQualificationRevision:
        return build_measure_qualification_revision(
            measure_qualification_id=current.measure_qualification_id,
            revision=current.revision + 1,
            qualification_id=current.qualification_id,
            base_claim_version=current.base_claim_version,
            base_claim_sha256=current.base_claim_sha256,
            target=current.target,
            context_of_use=current.context_of_use,
            population_context=current.population_context,
            stages=stages,
            evidence=evidence,
            reviews=reviews,
            operator_id=operator_id,
            created_at=self._now(),
            previous_revision_sha256=current.revision_sha256,
        )

    def _latest(
        self,
        owner_id: str,
        measure_qualification_id: str,
    ) -> MeasureQualificationRevision:
        row = self._latest_row(owner_id, measure_qualification_id)
        if row is None:
            raise MeasureQualificationNotFoundError("measure qualification not found")
        revision = self._decode(row)
        self.history(owner_id, measure_qualification_id)
        return revision

    def _latest_row(
        self,
        owner_id: str,
        measure_qualification_id: str,
    ) -> MeasureQualificationRevisionRecord | None:
        return (
            self._db.query(MeasureQualificationRevisionRecord)
            .filter(
                MeasureQualificationRevisionRecord.owner_id == owner_id,
                MeasureQualificationRevisionRecord.measure_qualification_id
                == measure_qualification_id,
            )
            .order_by(MeasureQualificationRevisionRecord.revision.desc())
            .first()
        )

    @staticmethod
    def _decode(
        row: MeasureQualificationRevisionRecord,
    ) -> MeasureQualificationRevision:
        try:
            revision = MeasureQualificationRevision.model_validate_json(row.revision_json)
        except ValueError as exc:
            raise MeasureQualificationIntegrityError(
                "persisted measure qualification is invalid"
            ) from exc
        if revision.revision_sha256 != row.revision_sha256:
            raise MeasureQualificationIntegrityError(
                "persisted measure qualification digest differs from its row"
            )
        return revision

    @staticmethod
    def _verify_chain(revisions: tuple[MeasureQualificationRevision, ...]) -> None:
        previous: str | None = None
        for expected, revision in enumerate(revisions, start=1):
            if revision.revision != expected:
                raise MeasureQualificationIntegrityError(
                    "measure qualification revision sequence is incomplete"
                )
            if revision.previous_revision_sha256 != previous:
                raise MeasureQualificationIntegrityError(
                    "measure qualification predecessor digest is invalid"
                )
            previous = revision.revision_sha256

    @staticmethod
    def _expect_revision(
        current: MeasureQualificationRevision,
        expected: int,
    ) -> None:
        if current.revision != expected:
            raise MeasureQualificationConflictError(
                f"expected revision {expected}, current revision is {current.revision}"
            )

    def _persist(
        self,
        owner_id: str,
        revision: MeasureQualificationRevision,
    ) -> None:
        self._db.add(
            MeasureQualificationRevisionRecord(
                owner_id=owner_id,
                measure_qualification_id=revision.measure_qualification_id,
                revision=revision.revision,
                qualification_id=revision.qualification_id,
                context_of_use=revision.context_of_use,
                revision_sha256=revision.revision_sha256,
                revision_json=revision.model_dump_json(by_alias=True),
                created_at=revision.created_at,
            )
        )
        try:
            self._db.commit()
        except IntegrityError as exc:
            self._db.rollback()
            raise MeasureQualificationConflictError(
                "concurrent measure qualification conflict"
            ) from exc
