# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Owner-scoped persistence for personal experiment studies
"""Immutable protocols, atomic observations, append-only events, and exports."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import func, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.contracts.blinded_study import AllocationReveal
from fluctara.contracts.self_tracking_results import (
    PeriodObservation,
    PeriodObservationCreate,
    StudyAnalysisV2,
    StudyEvent,
    StudyEventCreate,
    StudyExport,
    StudySnapshot,
    study_export_digest,
)
from fluctara.contracts.self_tracking_study import (
    DOUBLE_BLIND_ACTIVE_SHAM,
    ConditionCode,
    EventKind,
    PeriodPhase,
    PeriodPlan,
    StudyProtocol,
    StudyStatus,
)
from fluctara.db import field_seal
from fluctara.db.models import SelfTrackingPeriodRecord, SelfTrackingStudyRecord
from fluctara.experiments.analysis import analyse_study
from fluctara.experiments.health_records import (
    stop_without_text,
    stops_the_study,
    without_health_records,
)
from fluctara.experiments.persistence import (
    StudyConflictError,
    StudyPersistence,
    canonical_json,
    seal_phi_json,
)


class SelfTrackingStudyStore(StudyPersistence):
    """Relational owner-scoped study authority."""

    def __init__(self, db: Session, *, now: Callable[[], datetime] | None = None) -> None:
        """Configure persistence and timestamps for study events."""
        super().__init__(db)
        self._now = now or (lambda: datetime.now(UTC))

    def create(
        self,
        owner_id: str,
        protocol: StudyProtocol,
        allocation: AllocationReveal | None = None,
    ) -> StudySnapshot:
        """Persist one frozen protocol, its sealed allocation if blinded, and all schedule rows."""
        if (allocation is None) != (protocol.masking != DOUBLE_BLIND_ACTIVE_SHAM):
            raise ValueError("exactly the double-blind protocols carry a sealed allocation")
        now = self._now()
        self._db.add(
            SelfTrackingStudyRecord(
                owner_id=owner_id,
                study_id=protocol.study_id,
                protocol_sha256=protocol.protocol_sha256,
                protocol_json=canonical_json(protocol),
                status=StudyStatus.ACTIVE.value,
                created_at=now,
                updated_at=now,
                allocation_json=(
                    None if allocation is None else seal_phi_json(canonical_json(allocation))
                ),
            )
        )
        self._db.add_all(
            SelfTrackingPeriodRecord(
                owner_id=owner_id,
                study_id=protocol.study_id,
                period_index=plan.period_index,
                phase=plan.phase.value,
                plan_json=canonical_json(plan),
            )
            for plan in protocol.schedule
        )
        try:
            self._db.commit()
        except IntegrityError:
            self._db.rollback()
            raise StudyConflictError("study id already exists") from None
        return self.get(owner_id, protocol.study_id)

    def list(self, owner_id: str, *, include_health: bool = True) -> tuple[StudySnapshot, ...]:
        """List current owner studies newest first.

        Without ``include_health`` each study reads as it does without the biometric choice
        (:func:`fluctara.experiments.health_records.without_health_records`).
        """
        rows = (
            self._db.query(SelfTrackingStudyRecord)
            .filter(SelfTrackingStudyRecord.owner_id == owner_id)
            .order_by(SelfTrackingStudyRecord.updated_at.desc(), SelfTrackingStudyRecord.study_id)
            .all()
        )
        return tuple(self._read(row, include_health) for row in rows)

    def get(self, owner_id: str, study_id: str, *, include_health: bool = True) -> StudySnapshot:
        """Read one owner-scoped study snapshot, its health records only with ``include_health``."""
        return self._read(self._study_row(owner_id, study_id), include_health)

    def stops_study(self, owner_id: str, study_id: str, request: StudyEventCreate) -> bool:
        """Say whether ``request`` stops the study under its frozen stop rules."""
        protocol = StudyProtocol.model_validate_json(
            self._study_row(owner_id, study_id).protocol_json
        )
        return stops_the_study(protocol, request)

    def record_observation(
        self,
        owner_id: str,
        study_id: str,
        period_index: int,
        request: PeriodObservationCreate,
    ) -> StudySnapshot:
        """Atomically set the only observation admitted for a schedule period."""
        study = self._study_row(owner_id, study_id)
        self._require_active_and_digest(study, request.protocol_sha256)
        period = self._period_row(owner_id, study_id, period_index)
        if PeriodPhase(period.phase) is PeriodPhase.WASHOUT:
            raise StudyConflictError("washout periods do not accept outcome observations")
        blinded = study.allocation_json is not None
        intervention = PeriodPhase(period.phase) is PeriodPhase.INTERVENTION
        if blinded and intervention and period.playback_json is None:
            raise StudyConflictError("confirm this period's playback before its observation")
        now = self._now()
        observation = PeriodObservation(
            **request.model_dump(mode="python"),
            period_index=period_index,
            recorded_at=now,
        )
        result = self._db.execute(
            update(SelfTrackingPeriodRecord)
            .where(
                SelfTrackingPeriodRecord.row_id == period.row_id,
                SelfTrackingPeriodRecord.observation_json.is_(None),
            )
            .values(observation_json=seal_phi_json(canonical_json(observation)))
        )
        if int(getattr(result, "rowcount", 0)) != 1:
            self._db.rollback()
            existing = self._period_row(owner_id, study_id, period_index)
            assert existing.observation_json is not None
            prior = PeriodObservation.model_validate_json(
                field_seal.unseal(existing.observation_json)
            )
            if prior.model_dump(exclude={"recorded_at"}) != observation.model_dump(
                exclude={"recorded_at"}
            ):
                raise StudyConflictError("period observation is already frozen")
            return self.get(owner_id, study_id)
        study.updated_at = now
        self._apply_missingness_stop(owner_id, study)
        self._complete_if_ready(owner_id, study)
        self._commit("concurrent observation conflict")
        return self.get(owner_id, study_id)

    def add_event(
        self,
        owner_id: str,
        study_id: str,
        request: StudyEventCreate,
        *,
        keep_text: bool = True,
    ) -> StudySnapshot:
        """Append a participant event and apply prespecified stop rules.

        Without ``keep_text`` (no biometric choice) only a stopping event is accepted, and it is
        kept as its fixed sentence with no description and no severity; the caller refuses any
        other event before calling.
        """
        study = self._study_row(owner_id, study_id)
        if study.protocol_sha256 != request.protocol_sha256:
            raise StudyConflictError("protocol digest does not match the frozen study")
        if request.kind is EventKind.MANUAL_STOP and study.status != StudyStatus.ACTIVE.value:
            raise StudyConflictError("only an active study can be stopped")
        protocol = StudyProtocol.model_validate_json(study.protocol_json)
        if request.period_index is not None:
            self._period_row(owner_id, study_id, request.period_index)
        now = self._now()
        should_stop = stops_the_study(protocol, request)
        if not keep_text and not should_stop:
            raise StudyConflictError("only a stop can be recorded without the biometric choice")
        event = StudyEvent(
            **request.model_dump(mode="python"),
            event_id=f"event-{uuid.uuid4().hex}",
            occurred_at=now,
        )
        if not keep_text:
            event = stop_without_text(event)
        self._append_event(owner_id, study_id, event)
        if should_stop and study.status == StudyStatus.ACTIVE.value:
            study.status = StudyStatus.STOPPED.value
            study.stopped_reason = event.description
        study.updated_at = now
        self._commit("concurrent study event conflict")
        return self.get(owner_id, study_id, include_health=keep_text)

    def stop_for_safety(
        self,
        owner_id: str,
        study_id: str,
        reasons: tuple[str, ...],
    ) -> StudySnapshot:
        """Record one fail-closed system veto and stop future assignments."""
        study = self._study_row(owner_id, study_id)
        if not reasons or study.status != StudyStatus.ACTIVE.value:
            return self._snapshot(study)
        protocol = StudyProtocol.model_validate_json(study.protocol_json)
        now = self._now()
        description = " ".join(reasons)
        event = StudyEvent(
            protocol_sha256=protocol.protocol_sha256,
            kind=EventKind.SAFETY_VETO,
            description=description,
            event_id=f"event-{uuid.uuid4().hex}",
            occurred_at=now,
        )
        self._append_event(owner_id, study_id, event)
        study.status = StudyStatus.STOPPED.value
        study.stopped_reason = description
        study.updated_at = now
        self._commit("concurrent safety veto conflict")
        return self.get(owner_id, study_id)

    def next_period(self, owner_id: str, study_id: str) -> PeriodPlan | None:
        """Return the next incomplete baseline/intervention period for an active study."""
        study = self._study_row(owner_id, study_id)
        if study.status != StudyStatus.ACTIVE.value:
            return None
        row = (
            self._db.query(SelfTrackingPeriodRecord)
            .filter(
                SelfTrackingPeriodRecord.owner_id == owner_id,
                SelfTrackingPeriodRecord.study_id == study_id,
                SelfTrackingPeriodRecord.phase != PeriodPhase.WASHOUT.value,
                SelfTrackingPeriodRecord.observation_json.is_(None),
            )
            .order_by(SelfTrackingPeriodRecord.period_index)
            .first()
        )
        return PeriodPlan.model_validate_json(row.plan_json) if row is not None else None

    def analysis(
        self, owner_id: str, study_id: str, *, include_health: bool = True
    ) -> StudyAnalysisV2:
        """Run the frozen descriptive plan over the observations the caller may read."""
        snapshot = self.get(owner_id, study_id, include_health=include_health)
        return analyse_study(analysable_protocol(snapshot), snapshot.observations)

    def export(self, owner_id: str, study_id: str, *, include_health: bool = True) -> StudyExport:
        """Build one authenticated export of what the caller may read, changing nothing."""
        snapshot = self.get(owner_id, study_id, include_health=include_health)
        analysis = analyse_study(analysable_protocol(snapshot), snapshot.observations)
        exported_at = self._now()
        unchecked = StudyExport.model_construct(
            schema_id="fluctara.self-tracking-export.v2",
            snapshot=snapshot,
            analysis=analysis,
            exported_at=exported_at,
            export_sha256="0" * 64,
        )
        return StudyExport.model_validate(
            {
                "schema": "fluctara.self-tracking-export.v2",
                "snapshot": snapshot,
                "analysis": analysis,
                "exported_at": exported_at,
                "export_sha256": study_export_digest(unchecked),
            }
        )

    def _read(self, row: SelfTrackingStudyRecord, include_health: bool) -> StudySnapshot:
        snapshot = self._snapshot(row)
        return snapshot if include_health else without_health_records(snapshot)

    def _apply_missingness_stop(self, owner_id: str, study: SelfTrackingStudyRecord) -> None:
        protocol = StudyProtocol.model_validate_json(study.protocol_json)
        rows = (
            self._db.query(SelfTrackingPeriodRecord)
            .filter_by(owner_id=owner_id, study_id=study.study_id)
            .filter(SelfTrackingPeriodRecord.phase == PeriodPhase.INTERVENTION.value)
            .order_by(SelfTrackingPeriodRecord.period_index.desc())
            .all()
        )
        consecutive = 0
        for row in rows:
            if row.observation_json is None:
                continue
            observation = PeriodObservation.model_validate_json(
                field_seal.unseal(row.observation_json)
            )
            if observation.outcome_value is not None:
                break
            consecutive += 1
        if consecutive >= protocol.stop_rules.consecutive_missing_periods:
            study.status = StudyStatus.STOPPED.value
            study.stopped_reason = "Prespecified consecutive-missing-period stop rule reached."

    def _complete_if_ready(self, owner_id: str, study: SelfTrackingStudyRecord) -> None:
        remaining = (
            self._db.query(func.count(SelfTrackingPeriodRecord.row_id))
            .filter_by(owner_id=owner_id, study_id=study.study_id)
            .filter(
                SelfTrackingPeriodRecord.phase != PeriodPhase.WASHOUT.value,
                SelfTrackingPeriodRecord.observation_json.is_(None),
            )
            .scalar()
        )
        if remaining == 0 and study.status == StudyStatus.ACTIVE.value:
            study.status = StudyStatus.COMPLETED.value


def analysable_protocol(snapshot: StudySnapshot) -> StudyProtocol:
    """Return the protocol to analyse: a revealed double-blind study's arms filled in.

    A double-blind study conceals every intervention condition until it is completed or
    stopped, so its analysis has no analysable period before then. Afterwards the revealed
    allocation names each intervention period's arm in schedule order. The copy is for the
    calculation only; the authenticated protocol itself stays concealed.
    """
    if snapshot.allocation is None:
        return snapshot.protocol
    arms = iter(snapshot.allocation.conditions)
    schedule = tuple(
        plan.model_copy(update={"condition": next(arms)})
        if plan.condition is ConditionCode.CONCEALED
        else plan
        for plan in snapshot.protocol.schedule
    )
    return snapshot.protocol.model_copy(update={"schedule": schedule})
