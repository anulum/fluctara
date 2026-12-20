# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Certification Store
"""ORM-backed certification store — submissions, trials, insurance codes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.clinicalcert.reference import (
    FDA_510K_CONTENTS,
    NO_FEE_SCHEDULE,
    REGULATORY_STATUS,
    certification_route,
    mdr_requirements,
)
from fluctara.contracts.self_tracking_study import adverse_severity_label
from fluctara.db.persistent import PersistentEngineMixin


class ORMCertificationStore(PersistentEngineMixin):
    """Persistent certification store: submissions, trials, participants, insurance codes."""

    _engine_name = "clinicalcert"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Initialise the certification store with an optional SQLAlchemy session."""
        self._init_persistent(db)

    def create_submission(
        self,
        user_id: str,
        protocol_id: str,
        body: str = "",
        region: str = "",
        device_class: str = "",
        submission_type: str = "",
    ) -> dict[str, Any]:
        """Create and persist a regulatory submission owned by ``user_id``."""
        sid = uuid.uuid4().hex[:16]
        data = {
            "submission_id": sid,
            "user_id": user_id,
            "protocol_id": protocol_id,
            "body": body,
            "region": region,
            "device_class": device_class,
            "submission_type": submission_type,
            "status": "pending",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("submission", sid, data, user_id=user_id)
        return data

    def get_submission(
        self, submission_id: str, user_id: str | None = None
    ) -> dict[str, Any] | None:
        """Return a submission by ID, scoped to ``user_id`` when provided."""
        if user_id is not None:
            return self._load_owned("submission", submission_id, user_id)
        return self._load("submission", submission_id)

    def list_submissions(self, user_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        """List up to ``limit`` regulatory submissions, optionally scoped to ``user_id``."""
        return self._list_entities("submission", user_id=user_id, limit=limit)

    def register_trial(
        self,
        title: str,
        sponsor: str,
        phase: int = 1,
        owner_id: str | None = None,
        principal_investigator: str = "",
        sites: list[str] | None = None,
    ) -> dict[str, Any]:
        """Register and persist a clinical trial owned by ``owner_id`` when provided."""
        tid = uuid.uuid4().hex[:16]
        data = {
            "trial_id": tid,
            "title": title,
            "sponsor": sponsor,
            "phase": phase,
            "principal_investigator": principal_investigator,
            "sites": list(sites) if sites else [],
            "status": "registered",
            "enrollment": 0,
            "adverse_events": 0,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("trial", tid, data, user_id=owner_id or None)
        return data

    def get_trial(self, trial_id: str, user_id: str | None = None) -> dict[str, Any] | None:
        """Return a clinical trial by ID, scoped to ``user_id`` when provided."""
        if user_id is not None:
            return self._load_owned("trial", trial_id, user_id)
        return self._load("trial", trial_id)

    def add_insurance_code(self, code: str, description: str, category: str = "") -> dict[str, Any]:
        """Store a billing or reimbursement reference code in the shared directory."""
        data = {
            "code": code,
            "description": description,
            "category": category,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("insurance_code", code, data)
        return data

    def list_insurance_codes(
        self, category: str | None = None, limit: int | None = 100
    ) -> list[dict[str, Any]]:
        """List stored insurance codes, filtering by ``category`` before applying ``limit``."""
        if category is None:
            return self._list_entities("insurance_code", limit=limit)
        codes = self._list_entities("insurance_code", limit=None)
        filtered = [c for c in codes if c.get("category") == category]
        return filtered[:limit]

    def list_trials(self, user_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        """List up to ``limit`` clinical trials, optionally scoped to ``user_id``."""
        return self._list_entities("trial", user_id=user_id, limit=limit)

    def enroll_participant(
        self, trial_id: str, data: dict[str, Any], user_id: str | None = None
    ) -> dict[str, Any] | None:
        """Enrol a participant in a trial and atomically increment the enrolment counter."""
        if self.get_trial(trial_id, user_id=user_id) is None:
            return None
        pid = uuid.uuid4().hex[:16]
        rec = {**data, "participant_id": data.get("participant_id") or pid, "trial_id": trial_id}
        self._store("trial_participant", pid, rec, user_id=user_id)

        def _inc_enrollment(trial: dict[str, Any]) -> dict[str, Any]:
            trial["enrollment"] = int(trial.get("enrollment", 0)) + 1
            return trial

        self._mutate("trial", trial_id, _inc_enrollment)
        return rec

    def report_adverse_event(
        self, trial_id: str, data: dict[str, Any], user_id: str | None = None
    ) -> dict[str, Any] | None:
        """Record an adverse event for a trial and atomically increment its counter.

        Parameters
        ----------
        trial_id : str
            Trial associated with the adverse event.
        data : dict[str, Any]
            Fields supplied for the record.
        user_id : str | None
            Account identifier used to scope the operation.

        Returns
        -------
        dict[str, Any] | None
            Recorded event or ``None`` if the trial was not found.

        Notes
        -----
        ``ValueError`` — If ``data["severity"]`` is missing or not an
        ``AdverseSeverity`` label; nothing is stored and the counter is unchanged.
        """
        label = adverse_severity_label(data.get("severity"))
        if self.get_trial(trial_id, user_id=user_id) is None:
            return None
        eid = uuid.uuid4().hex[:16]
        rec = {
            **data,
            "severity": label,
            "event_id": eid,
            "trial_id": trial_id,
            "reported_at": datetime.now(UTC).isoformat(),
        }
        self._store("adverse_event", eid, rec, user_id=user_id)

        def _inc_adverse_events(trial: dict[str, Any]) -> dict[str, Any]:
            trial["adverse_events"] = int(trial.get("adverse_events", 0)) + 1
            return trial

        self._mutate("trial", trial_id, _inc_adverse_events)
        return rec

    def get_trial_metrics(self, trial_id: str, user_id: str | None = None) -> dict[str, Any] | None:
        """Return enrolment and adverse-event counts for a trial, or ``None`` if absent."""
        t = self.get_trial(trial_id, user_id=user_id)
        if not t:
            return None
        return {
            "trial_id": trial_id,
            "enrollment": int(t.get("enrollment", 0)),
            "adverse_events": int(t.get("adverse_events", 0)),
        }

    def get_roadmap(self) -> dict[str, Any]:
        """Return the certification route and where Fluctara stands with regulators.

        The answer used to be an empty phase list with the status ``in_progress``, which
        said nothing true: no submission exists.
        """
        return {"phases": certification_route(), "regulatory_status": REGULATORY_STATUS}

    def get_510k_checklist(self) -> list[dict[str, Any]]:
        """Return what a 510(k) submission contains; no item is claimed to be prepared."""
        return [{"item": item} for item in FDA_510K_CONTENTS]

    def get_ce_requirements(self) -> list[dict[str, Any]]:
        """Return what Regulation (EU) 2017/745 requires, each with its article."""
        return list(mdr_requirements())

    def assess_compliance_gap(self, completed_items: list[str]) -> dict[str, Any]:
        """Compare what the caller says is done against the 510(k) contents.

        Only the caller knows what it has prepared, so the answer counts exactly that and
        names the rest; nothing here inspects a document, scores readiness or estimates
        effort.
        """
        completed = {item.strip().lower() for item in completed_items if item.strip()}
        outstanding = [item for item in FDA_510K_CONTENTS if item.lower() not in completed]
        return {
            "reported_complete": sorted(completed),
            "outstanding": outstanding,
            "total": len(FDA_510K_CONTENTS),
            "basis": (
                "Set difference between the items the caller reported and the contents of a "
                "510(k) submission. Nothing was inspected or scored."
            ),
            "regulatory_status": REGULATORY_STATUS,
        }

    def calculate_reimbursement(self, code: str, units: float, payer: str) -> dict[str, Any]:
        """Refuse to state an amount; no fee schedule is loaded.

        The answer used to be a flat 0.0, which reads as "nothing is reimbursed" rather
        than "nobody here knows".
        """
        del units, payer
        return {"code": code, "amount": None, "reason": NO_FEE_SCHEDULE}

    def list_all_submissions(
        self, user_id: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        """List up to ``limit`` regulatory submissions (alias of :meth:`list_submissions`)."""
        return self._list_entities("submission", user_id=user_id, limit=limit)
