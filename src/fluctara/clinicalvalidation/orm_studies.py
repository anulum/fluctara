# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Validation Study Store
"""ORM-backed validation study store — studies, participants, adverse events.

Authorisation. A study is a sole-owner resource: it is stamped with its creating
investigator's id (the ``user_id`` owner column) and every by-id study read/mutate
resolves through ``_load_owned`` so a foreign or missing study is indistinguishable
(no existence oracle). Participants and adverse events are stamped with the same
owner (the investigator enrolling/reporting), so a participant/AE record is reached
only by the investigator who owns it. Compliance registration is tracked by a
per-study ``compliance_owner`` marker so only the registrant may update or read a
study's compliance and audit trail. The ``user_id`` parameters default to ``None``
so direct/in-process callers (and the engine unit tests) stay byte-unchanged; the
REST routes always pass the authenticated caller.

Instruments. Listing, lookup and scoring go through the shared questionnaire catalogue
(:mod:`fluctara.clinicalvalidation.instrument_scoring`): an instrument is listed with its
licence and availability, an unknown one raises ``KeyError``, an unlicensed one
``QuestionnaireUnavailableError`` and answers that do not fit it ``ResponseError``; an
assessment is stored only after it has been scored by the catalogue's rules.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.clinicalvalidation.instrument_scoring import (
    VALIDATION_CATALOGUE_IDS,
    catalogue_terms,
    score_catalogued,
)
from fluctara.contracts.self_tracking_study import AdverseSeverity
from fluctara.db.persistent import PersistentEngineMixin


def _scored(instrument_id: str, responses: list[int]) -> dict[str, Any]:
    """Score ``responses`` for the library instrument ``instrument_id`` by the catalogue."""
    return {
        "instrument_id": instrument_id,
        **score_catalogued(VALIDATION_CATALOGUE_IDS[instrument_id], responses),
    }


class ORMValidationStudyStore(PersistentEngineMixin):
    """Persistent validation study store: studies, participants, adverse events."""

    _engine_name = "clinicalvalidation"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None):
        """Bind the store to ``db``, or keep records in memory without one."""
        self._init_persistent(db)

    def create_study(
        self,
        title: str,
        principal_investigator: str,
        arm_count: int = 2,
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Create a draft study owned by ``user_id`` (when given) and return it."""
        sid = uuid.uuid4().hex[:16]
        data = {
            "study_id": sid,
            "title": title,
            "principal_investigator": principal_investigator,
            "arm_count": arm_count,
            "status": "draft",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("study", sid, data, user_id=user_id)
        return data

    def get_study(self, study_id: str, user_id: str | None = None) -> dict[str, Any] | None:
        """Return the study; with ``user_id`` only if that account owns it, else ``None``."""
        if user_id is not None:
            return self._load_owned("study", study_id, user_id)
        return self._load("study", study_id)

    def list_studies(
        self,
        user_id: str | None = None,
        limit: int | None = 50,
        *,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return up to ``limit`` studies (all if ``None``), filtering ``status`` before capping."""
        if status is None:
            return self._list_entities("study", user_id=user_id, limit=limit)
        rows = [
            s
            for s in self._list_entities("study", user_id=user_id, limit=None)
            if s.get("status") == status
        ]
        return rows[:limit] if limit is not None else rows

    def enroll_participant(
        self, study_id: str, user_id: str, arm: str = "control"
    ) -> dict[str, Any]:
        """Enrol a participant into ``arm`` as given (no randomisation), owned by ``user_id``."""
        pid = uuid.uuid4().hex[:16]
        data = {
            "participant_id": pid,
            "study_id": study_id,
            "user_id": user_id,
            "arm": arm,
            "enrolled_at": datetime.now(UTC).isoformat(),
        }
        self._store("participant", pid, data, user_id=user_id)
        return data

    def get_participant(
        self, participant_id: str, user_id: str | None = None
    ) -> dict[str, Any] | None:
        """Return the participant; with ``user_id`` only if that account owns it, else ``None``."""
        if user_id is not None:
            return self._load_owned("participant", participant_id, user_id)
        return self._load("participant", participant_id)

    def list_participants(
        self,
        user_id: str | None = None,
        limit: int | None = 100,
        *,
        study_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return up to ``limit`` participants (all when ``None``), filtering ``study_id`` first."""
        if study_id is None:
            return self._list_entities("participant", user_id=user_id, limit=limit)
        rows = [
            p
            for p in self._list_entities("participant", user_id=user_id, limit=None)
            if p.get("study_id") == study_id
        ]
        return rows[:limit] if limit is not None else rows

    def report_adverse_event(
        self,
        study_id: str,
        participant_id: str,
        severity: str,
        description: str,
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Record an adverse event with the severity as given, owned by ``user_id``.

        Parameters
        ----------
        study_id : str
            Study to which the adverse event belongs.
        participant_id : str
            Participant associated with the adverse event.
        severity : str
            Severity assigned to the adverse event.
        description : str
            Human-readable description of the record.
        user_id : str | None
            Account identifier used to scope the operation.

        Returns
        -------
        dict[str, Any]
            Stored event details for the study participant.

        Raises
        ------
        ValueError
            If ``severity`` is not an ``AdverseSeverity`` label. An unknown label is
            refused rather than stored, so nothing downstream reads it as milder.
        """
        accepted = tuple(level.value for level in AdverseSeverity)
        if severity not in accepted:
            raise ValueError(f"severity must be one of {', '.join(accepted)}; got {severity!r}")
        eid = uuid.uuid4().hex[:16]
        data = {
            "event_id": eid,
            "study_id": study_id,
            "participant_id": participant_id,
            "severity": severity,
            "description": description,
            "reported_at": datetime.now(UTC).isoformat(),
        }
        self._store("adverse_event", eid, data, user_id=user_id)
        return data

    def list_adverse_events(
        self,
        user_id: str | None = None,
        limit: int | None = 100,
        *,
        study_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return up to ``limit`` adverse events (all if ``None``), filtering ``study_id`` first."""
        if study_id is None:
            return self._list_entities("adverse_event", user_id=user_id, limit=limit)
        rows = [
            a
            for a in self._list_entities("adverse_event", user_id=user_id, limit=None)
            if a.get("study_id") == study_id
        ]
        return rows[:limit] if limit is not None else rows

    def dashboard_counts(self, user_id: str | None = None) -> dict[str, int]:
        """Return exact counts of studies, participants and adverse events for ``user_id``."""
        return {
            "total_studies": self._count_entities("study", user_id=user_id),
            "total_participants": self._count_entities("participant", user_id=user_id),
            "total_aes": self._count_entities("adverse_event", user_id=user_id),
        }

    def record_assessment(
        self,
        participant_id: str,
        instrument_id: str,
        responses: list[int],
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Score and store one assessment; nothing is stored when the scoring refuses it.

        Parameters
        ----------
        participant_id : str
            Participant associated with the adverse event.
        instrument_id : str
            Identifier of the assessment instrument.
        responses : list[int]
            Answers to score with the selected assessment instrument.
        user_id : str | None
            Account identifier used to scope the operation.

        Returns
        -------
        dict[str, Any]
            Recorded assessment and its score.

        Notes
        -----
        ``KeyError`` — If the library has no such instrument.

        ``QuestionnaireUnavailableError`` — If Fluctara may not use it.

        ``ResponseError`` — If the responses do not fit it.
        """
        scored = _scored(instrument_id, responses)
        aid = uuid.uuid4().hex[:16]
        data = {
            "assessment_id": aid,
            "participant_id": participant_id,
            "instrument_id": instrument_id,
            "responses": scored["responses"],
            "score": scored["score"],
            "band": scored["band"],
            "safety_flags": scored["safety_flags"],
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        self._store("assessment", aid, data, user_id=user_id)
        if "crisis_support" in scored:
            return {**data, "crisis_support": scored["crisis_support"]}
        return data

    def list_instruments(self, domain: str | None = None) -> list[dict[str, Any]]:
        """Return the library's instruments with their catalogue licence and availability."""
        from fluctara.clinicalvalidation.suite import InstrumentLibrary

        return [
            {**item, **catalogue_terms(VALIDATION_CATALOGUE_IDS[item["instrument_id"]])}
            for item in InstrumentLibrary().list(domain)
        ]

    def get_instrument(self, instrument_id: str) -> dict[str, Any] | None:
        """Return one instrument with its catalogue terms, or ``None`` when unknown."""
        from dataclasses import asdict

        from fluctara.clinicalvalidation.suite import InstrumentLibrary

        inst = InstrumentLibrary().get(instrument_id)
        if inst is None:
            return None
        return {**asdict(inst), **catalogue_terms(VALIDATION_CATALOGUE_IDS[instrument_id])}

    def score_instrument(self, instrument_id: str, responses: list[int]) -> dict[str, Any]:
        """Score ``responses`` by the catalogue without storing them.

        Parameters
        ----------
        instrument_id : str
            Identifier of the assessment instrument.
        responses : list[int]
            Answers to score with the selected assessment instrument.

        Returns
        -------
        dict[str, Any]
            Scores calculated from the instrument responses.

        Notes
        -----
        ``KeyError`` — If the library has no such instrument.

        ``QuestionnaireUnavailableError`` — If Fluctara may not use it.

        ``ResponseError`` — If the responses do not fit it.
        """
        return _scored(instrument_id, responses)

    def compliance_owner(self, study_id: str) -> str | None:
        """Return the account that registered compliance for ``study_id``, if any."""
        marker = self._load("compliance_owner", study_id)
        return str(marker["user_id"]) if marker else None

    def register_compliance(
        self, study_id: str, region: str, user_id: str | None = None
    ) -> dict[str, Any]:
        """Atomically claim ``study_id`` compliance ownership for ``user_id`` and record ``region``.

        Parameters
        ----------
        study_id : str
            Study to which the adverse event belongs.
        region : str
            Jurisdiction for the compliance record.
        user_id : str | None
            Account identifier used to scope the operation.

        Returns
        -------
        dict[str, Any]
            Registration details for the study and jurisdiction.

        Raises
        ------
        PermissionError
            If a different account already holds the compliance registration for ``study_id``.
        """
        if user_id is not None:
            claimed = self._store_if_absent(
                "compliance_owner",
                study_id,
                {"study_id": study_id, "user_id": user_id},
                user_id=user_id,
            )
            if str(claimed["user_id"]) != user_id:
                raise PermissionError("Compliance already registered for this study")
        key = f"{study_id}_{region}"
        data = {
            "study_id": study_id,
            "region": region,
            "status": "registered",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("compliance", key, data, user_id=user_id)
        return data

    def update_compliance_status(
        self, study_id: str, requirement: str, status: str, user_id: str | None = None
    ) -> dict[str, Any]:
        """Store a requirement's status as given; the route checks the compliance owner first."""
        key = f"{study_id}_{requirement}"
        data = {
            "study_id": study_id,
            "requirement": requirement,
            "status": status,
            "updated_at": datetime.now(UTC).isoformat(),
        }
        self._store("compliance_status", key, data, user_id=user_id)
        return data

    def get_compliance_report(self, study_id: str) -> dict[str, Any]:
        """Return a pending report with no requirements; stored statuses are not read yet."""
        return {"study_id": study_id, "requirements": [], "status": "pending"}

    def get_audit_trail(self, study_id: str) -> list[dict[str, Any]]:
        """Return an empty list; no audit trail is kept yet."""
        return []
