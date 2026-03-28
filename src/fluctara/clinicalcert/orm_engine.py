# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed clinical certification engine — submissions, trials, insurance codes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMClinicalCertEngine(PersistentEngineMixin):
    _engine_name = "clinicalcert"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_submission(self, user_id: str, protocol_id: str, body: str = "") -> dict[str, Any]:
        sid = uuid.uuid4().hex[:16]
        data = {
            "submission_id": sid,
            "user_id": user_id,
            "protocol_id": protocol_id,
            "body": body,
            "status": "pending",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("submission", sid, data, user_id=user_id)
        return data

    def get_submission(self, submission_id: str) -> dict[str, Any] | None:
        return self._load("submission", submission_id)

    def list_submissions(self, user_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("submission", user_id=user_id, limit=limit)

    def register_trial(self, title: str, sponsor: str, phase: int = 1) -> dict[str, Any]:
        tid = uuid.uuid4().hex[:16]
        data = {
            "trial_id": tid,
            "title": title,
            "sponsor": sponsor,
            "phase": phase,
            "status": "registered",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("trial", tid, data)
        return data

    def get_trial(self, trial_id: str) -> dict[str, Any] | None:
        return self._load("trial", trial_id)

    def add_insurance_code(self, code: str, description: str, category: str = "") -> dict[str, Any]:
        data = {
            "code": code,
            "description": description,
            "category": category,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("insurance_code", code, data)
        return data

    def list_insurance_codes(self, limit: int = 100) -> list[dict[str, Any]]:
        return self._list_entities("insurance_code", limit=limit)

    def list_trials(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("trial", limit=limit)

    def enroll_participant(self, trial_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
        t = self._load("trial", trial_id)
        if not t:
            return None
        pid = uuid.uuid4().hex[:16]
        rec = {"participant_id": pid, "trial_id": trial_id, **data}
        self._store("trial_participant", pid, rec)
        return rec

    def report_adverse_event(self, trial_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
        t = self._load("trial", trial_id)
        if not t:
            return None
        eid = uuid.uuid4().hex[:16]
        rec = {
            "event_id": eid,
            "trial_id": trial_id,
            **data,
            "reported_at": datetime.now(UTC).isoformat(),
        }
        self._store("adverse_event", eid, rec)
        return rec

    def get_trial_metrics(self, trial_id: str) -> dict[str, Any] | None:
        t = self._load("trial", trial_id)
        if not t:
            return None
        return {"trial_id": trial_id, "enrollment": 0, "adverse_events": 0}

    def get_roadmap(self) -> dict[str, Any]:
        return {"phases": [], "status": "in_progress"}

    def get_510k_checklist(self) -> list[dict[str, Any]]:
        return []

    def get_ce_requirements(self) -> list[dict[str, Any]]:
        return []

    def assess_compliance_gap(self, completed_items: list[str]) -> dict[str, Any]:
        return {"completed": len(completed_items), "total": 0, "gaps": []}

    def calculate_reimbursement(self, code: str, units: float, payer: str) -> dict[str, Any]:
        return {"code": code, "units": units, "payer": payer, "amount": 0.0}

    def list_all_submissions(
        self, user_id: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        return self._list_entities("submission", user_id=user_id, limit=limit)
