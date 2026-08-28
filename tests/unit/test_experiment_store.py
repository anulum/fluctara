# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Relational self-tracking study store tests
"""Use real SQLite rows to prove lifecycle, immutability, BOLA, and stops."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.contracts.self_tracking_results import (
    PeriodObservationCreate,
    StudyEventCreate,
)
from fluctara.contracts.self_tracking_study import (
    AdverseSeverity,
    EventKind,
    FrozenOutcomeRegistry,
    FrozenProgramme,
    PeriodPhase,
    StudyProtocol,
    StudyStatus,
)
from fluctara.db.models import Base
from fluctara.experiments.assignment import build_protocol
from fluctara.experiments.persistence import StudyConflictError, StudyNotFoundError
from fluctara.experiments.store import SelfTrackingStudyStore
from tests.unit.test_experiment_assignment import NOW, _request

_ENGINE = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_Session = sessionmaker(bind=_ENGINE, autoflush=False, expire_on_commit=False)


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    Base.metadata.drop_all(_ENGINE)
    Base.metadata.create_all(_ENGINE)
    yield


def _protocol(study_id: str = "study-store", **changes: object) -> StudyProtocol:
    return build_protocol(
        study_id=study_id,
        request=_request(**changes),
        programme_a=FrozenProgramme(
            programme_id="programme.a",
            version="1.0.0",
            name="Programme A",
            content_sha256="a" * 64,
            qualification_id="qualification.a",
            qualification_version=1,
            qualification_sha256="c" * 64,
        ),
        programme_b=FrozenProgramme(
            programme_id="programme.b",
            version="1.0.0",
            name="Programme B",
            content_sha256="b" * 64,
            qualification_id="qualification.b",
            qualification_version=1,
            qualification_sha256="d" * 64,
        ),
        outcome_registry=FrozenOutcomeRegistry(
            registry_id="registry.personal",
            revision=1,
            registry_sha256="e" * 64,
            primary_outcome_id="outcome.focus",
            primary_outcome_label="Focus",
            unit="{score}",
            direction="higher_better",
        ),
        created_at=NOW,
    )


class Clock:
    def __init__(self) -> None:
        self.value = NOW

    def __call__(self) -> datetime:
        self.value += timedelta(minutes=1)
        return self.value


def _observed(protocol_sha256: str, value: float = 5.0) -> PeriodObservationCreate:
    return PeriodObservationCreate(
        protocol_sha256=protocol_sha256,
        adherence=1.0,
        outcome_value=value,
    )


def _missing(protocol_sha256: str) -> PeriodObservationCreate:
    return PeriodObservationCreate(
        protocol_sha256=protocol_sha256,
        adherence=0.0,
        missing_reason="Skipped",
    )


def test_create_list_get_owner_scope_and_duplicate_conflict() -> None:
    clock = Clock()
    with _Session() as db:
        store = SelfTrackingStudyStore(db, now=clock)
        protocol = _protocol()
        created = store.create("owner", protocol)

        assert created.status is StudyStatus.ACTIVE
        assert store.list("owner") == (created,)
        assert store.list("other") == ()
        assert store.get("owner", protocol.study_id) == created
        with pytest.raises(StudyNotFoundError):
            store.get("other", protocol.study_id)
        with pytest.raises(StudyConflictError, match="already exists"):
            store.create("owner", protocol)


def test_observation_is_atomic_idempotent_and_period_bounded() -> None:
    clock = Clock()
    protocol = _protocol()
    with _Session() as db:
        store = SelfTrackingStudyStore(db, now=clock)
        store.create("owner", protocol)
        baseline = protocol.schedule[0]
        first = store.record_observation(
            "owner", protocol.study_id, baseline.period_index, _observed(protocol.protocol_sha256)
        )
        replay = store.record_observation(
            "owner", protocol.study_id, baseline.period_index, _observed(protocol.protocol_sha256)
        )
        assert replay.observations == first.observations

        with pytest.raises(StudyConflictError, match="already frozen"):
            store.record_observation(
                "owner",
                protocol.study_id,
                baseline.period_index,
                _observed(protocol.protocol_sha256, 9.0),
            )
        washout = next(item for item in protocol.schedule if item.phase is PeriodPhase.WASHOUT)
        with pytest.raises(StudyConflictError, match="washout"):
            store.record_observation(
                "owner",
                protocol.study_id,
                washout.period_index,
                _observed(protocol.protocol_sha256),
            )
        with pytest.raises(StudyNotFoundError, match="period"):
            store.record_observation(
                "owner", protocol.study_id, 60, _observed(protocol.protocol_sha256)
            )
        with pytest.raises(StudyConflictError, match="digest"):
            store.record_observation(
                "owner",
                protocol.study_id,
                protocol.schedule[2].period_index,
                _observed("f" * 64),
            )


def test_complete_lifecycle_analysis_export_and_next_period() -> None:
    clock = Clock()
    protocol = _protocol(cycles=2)
    with _Session() as db:
        store = SelfTrackingStudyStore(db, now=clock)
        store.create("owner", protocol)
        assert store.next_period("owner", protocol.study_id) == protocol.schedule[0]
        for plan in protocol.schedule:
            if plan.phase is not PeriodPhase.WASHOUT:
                store.record_observation(
                    "owner",
                    protocol.study_id,
                    plan.period_index,
                    _observed(
                        protocol.protocol_sha256,
                        2.0 if plan.condition and plan.condition.value == "A" else 4.0,
                    ),
                )
        snapshot = store.get("owner", protocol.study_id)
        result = store.analysis("owner", protocol.study_id)
        exported = store.export("owner", protocol.study_id)

        assert snapshot.status is StudyStatus.COMPLETED
        assert store.next_period("owner", protocol.study_id) is None
        assert result.mean_difference_b_minus_a == 2.0
        assert exported.snapshot == snapshot
        assert exported.export_sha256 != "0" * 64
        with pytest.raises(StudyConflictError, match="not active"):
            store.record_observation(
                "owner", protocol.study_id, 0, _observed(protocol.protocol_sha256)
            )


def test_adverse_manual_and_missingness_stop_rules_are_prespecified() -> None:
    clock = Clock()
    protocol = _protocol()
    with _Session() as db:
        store = SelfTrackingStudyStore(db, now=clock)
        store.create("owner", protocol)
        intervention = next(
            item for item in protocol.schedule if item.phase is PeriodPhase.INTERVENTION
        )
        mild = store.add_event(
            "owner",
            protocol.study_id,
            StudyEventCreate(
                protocol_sha256=protocol.protocol_sha256,
                kind=EventKind.ADVERSE_EVENT,
                description="Brief discomfort",
                period_index=intervention.period_index,
                severity=AdverseSeverity.MILD,
            ),
        )
        assert mild.status is StudyStatus.ACTIVE
        stopped = store.add_event(
            "owner",
            protocol.study_id,
            StudyEventCreate(
                protocol_sha256=protocol.protocol_sha256,
                kind=EventKind.ADVERSE_EVENT,
                description="Persistent discomfort",
                severity=AdverseSeverity.MODERATE,
            ),
        )
        assert stopped.status is StudyStatus.STOPPED
        assert store.next_period("owner", protocol.study_id) is None
        with pytest.raises(StudyConflictError, match="active study"):
            store.add_event(
                "owner",
                protocol.study_id,
                StudyEventCreate(
                    protocol_sha256=protocol.protocol_sha256,
                    kind=EventKind.MANUAL_STOP,
                    description="Stop again",
                ),
            )

    missing_protocol = _protocol("study-missing")
    with _Session() as db:
        store = SelfTrackingStudyStore(db, now=clock)
        store.create("owner", missing_protocol)
        interventions = [
            item for item in missing_protocol.schedule if item.phase is PeriodPhase.INTERVENTION
        ]
        store.record_observation(
            "owner",
            missing_protocol.study_id,
            interventions[0].period_index,
            _missing(missing_protocol.protocol_sha256),
        )
        stopped = store.record_observation(
            "owner",
            missing_protocol.study_id,
            interventions[1].period_index,
            _missing(missing_protocol.protocol_sha256),
        )
        assert stopped.status is StudyStatus.STOPPED
        assert "missing" in (stopped.stopped_reason or "")


def test_deviation_manual_stop_and_system_safety_veto_are_append_only() -> None:
    clock = Clock()
    protocol = _protocol()
    with _Session() as db:
        store = SelfTrackingStudyStore(db, now=clock)
        store.create("owner", protocol)
        with pytest.raises(StudyNotFoundError, match="period"):
            store.add_event(
                "owner",
                protocol.study_id,
                StudyEventCreate(
                    protocol_sha256=protocol.protocol_sha256,
                    kind=EventKind.DEVIATION,
                    description="Late start",
                    period_index=64,
                ),
            )
        deviation = store.add_event(
            "owner",
            protocol.study_id,
            StudyEventCreate(
                protocol_sha256=protocol.protocol_sha256,
                kind=EventKind.DEVIATION,
                description="Late start",
            ),
        )
        assert len(deviation.events) == 1
        unchanged = store.stop_for_safety("owner", protocol.study_id, ())
        assert unchanged.status is StudyStatus.ACTIVE
        stopped = store.stop_for_safety(
            "owner", protocol.study_id, ("Programme A is no longer qualified.",)
        )
        replay = store.stop_for_safety(
            "owner", protocol.study_id, ("Programme A is no longer qualified.",)
        )
        assert stopped.status is StudyStatus.STOPPED
        assert len(replay.events) == 2

    manual_protocol = _protocol("study-manual")
    with _Session() as db:
        store = SelfTrackingStudyStore(db, now=clock)
        store.create("owner", manual_protocol)
        stopped = store.add_event(
            "owner",
            manual_protocol.study_id,
            StudyEventCreate(
                protocol_sha256=manual_protocol.protocol_sha256,
                kind=EventKind.MANUAL_STOP,
                description="Personal choice",
            ),
        )
        assert stopped.stopped_reason == "Personal choice"


def test_event_rejects_wrong_protocol_digest() -> None:
    with _Session() as db:
        protocol = _protocol()
        store = SelfTrackingStudyStore(db)
        store.create("owner", protocol)
        with pytest.raises(StudyConflictError, match="digest"):
            store.add_event(
                "owner",
                protocol.study_id,
                StudyEventCreate(
                    protocol_sha256="f" * 64,
                    kind=EventKind.DEVIATION,
                    description="Wrong protocol",
                ),
            )
