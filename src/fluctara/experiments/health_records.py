# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal study health records under the biometric choice
"""Which parts of a personal study are health records, and how they leave with the choice.

A personal self-tracking study keeps typed health self-reports: each period's observation
(value, missing reason and note), deviations, and what the account holder wrote about an
adverse event or a stop. They are kept only while ``PUR-BIOMETRIC`` allows collection (owner
decision #24, applied to the tracker on 2026-12-12). The owner decided on 2026-12-16 that:

* a manual stop, or an adverse event at or above the study's stop threshold, always stops the
  study; without the choice only a fixed sentence is kept, with no description and no severity;
* withdrawing or refusing the choice deletes only the health records; the protocol, schedule,
  status and stop records stay, so the study can go on after a new grant.

A stop kept without the choice is a manual stop with :data:`MANUAL_STOP_SENTENCE`, or, for an
adverse event (whose severity the contract requires), a service-recorded safety stop with
:data:`SAFETY_STOP_SENTENCE`. Safety vetoes are written by the service only and hold no
reported text, so they always stay. :func:`without_health_records` hides the records from a
read without the choice; :func:`forget_study_health_records` deletes them on withdrawal.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from fluctara.contracts.self_tracking_results import StudyEvent, StudyEventCreate, StudySnapshot
from fluctara.contracts.self_tracking_study import (
    AdverseSeverity,
    EventKind,
    StudyProtocol,
)
from fluctara.db import field_seal
from fluctara.db.models import (
    SelfTrackingEventRecord,
    SelfTrackingPeriodRecord,
    SelfTrackingStudyRecord,
)
from fluctara.experiments.persistence import (
    StudyPersistence,
    canonical_json,
    seal_phi_json,
)

MANUAL_STOP_SENTENCE = (
    "Stopped by the account holder; details are kept only with the biometric choice."
)
"""The kept text of a manual stop recorded or retained without the biometric choice."""

SAFETY_STOP_SENTENCE = (
    "Stopped for safety after a report by the account holder; details are kept only with the "
    "biometric choice."
)
"""The kept text of an adverse-event stop recorded or retained without the biometric choice."""

SEVERITY_RANK = {
    AdverseSeverity.MILD: 0,
    AdverseSeverity.MODERATE: 1,
    AdverseSeverity.SEVERE: 2,
    AdverseSeverity.URGENT_HELP_SUGGESTED: 3,
}
"""Order of adverse severities, compared with the protocol's stop threshold."""


def stops_the_study(protocol: StudyProtocol, request: StudyEventCreate) -> bool:
    """Say whether an event stops the study under its prespecified stop rules.

    Parameters
    ----------
    protocol : StudyProtocol
        The study's frozen protocol, which holds the adverse-severity stop threshold.
    request : StudyEventCreate
        The event the account holder reports.

    Returns
    -------
    bool
        ``True`` for a manual stop and for an adverse event at or above the threshold.
    """
    if request.kind is EventKind.MANUAL_STOP:
        return True
    return (
        request.severity is not None
        and SEVERITY_RANK[request.severity] >= SEVERITY_RANK[protocol.stop_rules.adverse_severity]
    )


def stop_without_text(event: StudyEvent) -> StudyEvent:
    """Return the stop record kept for ``event`` without the biometric choice.

    Parameters
    ----------
    event : StudyEvent
        A manual stop, or an adverse event that stops the study.

    Returns
    -------
    StudyEvent
        The same event identity and time, with a fixed sentence and no severity; an adverse
        event becomes a service-recorded safety stop because its kind requires a severity.
    """
    manual = event.kind is EventKind.MANUAL_STOP
    return StudyEvent(
        protocol_sha256=event.protocol_sha256,
        kind=EventKind.MANUAL_STOP if manual else EventKind.SAFETY_VETO,
        description=MANUAL_STOP_SENTENCE if manual else SAFETY_STOP_SENTENCE,
        period_index=event.period_index,
        severity=None,
        event_id=event.event_id,
        occurred_at=event.occurred_at,
    )


def _kept_without_choice(protocol: StudyProtocol, event: StudyEvent) -> StudyEvent | None:
    """Return what of ``event`` stays without the choice, or ``None`` when nothing does."""
    reduced = event.kind is EventKind.MANUAL_STOP and event.description == MANUAL_STOP_SENTENCE
    if event.kind is EventKind.SAFETY_VETO or reduced:
        return event
    if event.kind is EventKind.DEVIATION or not stops_the_study(protocol, event):
        return None
    return stop_without_text(event)


def without_health_records(snapshot: StudySnapshot) -> StudySnapshot:
    """Return ``snapshot`` as it reads without the biometric choice.

    Parameters
    ----------
    snapshot : StudySnapshot
        The complete study as stored.

    Returns
    -------
    StudySnapshot
        No observations, no deviations and no adverse events below the stop threshold; stops
        reduced to their fixed sentences; a stop reason the account holder wrote replaced by the
        sentence of the stop it came from (only a stop sets the reason); safety vetoes,
        protocol, schedule and status unchanged.
    """
    events: list[StudyEvent] = []
    stopped_reason = snapshot.stopped_reason
    for event in snapshot.events:
        kept = _kept_without_choice(snapshot.protocol, event)
        if kept is not None:
            events.append(kept)
        if kept is not None and kept is not event and stopped_reason == event.description:
            stopped_reason = kept.description
    return snapshot.model_copy(
        update={"observations": (), "events": tuple(events), "stopped_reason": stopped_reason}
    )


def forget_study_health_records(user_id: str, db: Session) -> int:
    """Delete an account's study health records when its biometric choice ends.

    Observations are cleared from their periods, deviations and adverse events below the stop
    threshold are deleted, and stops keep only their fixed sentences. Protocols, schedules,
    statuses and safety vetoes stay, so a study can continue after a new grant.

    Parameters
    ----------
    user_id : str
        Account whose choice ended.
    db : Session
        Session the withdrawal route or the rights component works in.

    Returns
    -------
    int
        How many observations and events were deleted or reduced.
    """
    StudyPersistence(db).reserve_subject(user_id)
    removed = 0
    studies = db.query(SelfTrackingStudyRecord).filter_by(owner_id=user_id).all()
    for study in studies:
        protocol = StudyProtocol.model_validate_json(study.protocol_json)
        periods = (
            db.query(SelfTrackingPeriodRecord)
            .filter_by(owner_id=user_id, study_id=study.study_id)
            .filter(SelfTrackingPeriodRecord.observation_json.is_not(None))
            .all()
        )
        for period in periods:
            period.observation_json = None
            removed += 1
        rows = db.query(SelfTrackingEventRecord).filter_by(
            owner_id=user_id, study_id=study.study_id
        )
        for row in rows.all():
            event = StudyEvent.model_validate_json(field_seal.unseal(row.event_json))
            kept = _kept_without_choice(protocol, event)
            if kept is event:
                continue
            removed += 1
            if kept is not None and study.stopped_reason == event.description:
                study.stopped_reason = kept.description
            if kept is None:
                db.delete(row)
            else:
                row.event_json = seal_phi_json(canonical_json(kept))
    db.commit()
    return removed
