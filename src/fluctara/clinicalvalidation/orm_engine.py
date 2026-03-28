# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed clinical validation engine — studies, participants, adverse events."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMClinicalValidationEngine(PersistentEngineMixin):
    _engine_name = "clinicalvalidation"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_study(
        self, title: str, principal_investigator: str, arm_count: int = 2
    ) -> dict[str, Any]:
        sid = uuid.uuid4().hex[:16]
        data = {
            "study_id": sid,
            "title": title,
            "principal_investigator": principal_investigator,
            "arm_count": arm_count,
            "status": "draft",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("study", sid, data)
        return data

    def get_study(self, study_id: str) -> dict[str, Any] | None:
        return self._load("study", study_id)

    def list_studies(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("study", limit=limit)

    def enroll_participant(
        self, study_id: str, user_id: str, arm: str = "control"
    ) -> dict[str, Any]:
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

    def list_participants(
        self, user_id: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        return self._list_entities("participant", user_id=user_id, limit=limit)

    def report_adverse_event(
        self, study_id: str, participant_id: str, severity: str, description: str
    ) -> dict[str, Any]:
        eid = uuid.uuid4().hex[:16]
        data = {
            "event_id": eid,
            "study_id": study_id,
            "participant_id": participant_id,
            "severity": severity,
            "description": description,
            "reported_at": datetime.now(UTC).isoformat(),
        }
        self._store("adverse_event", eid, data)
        return data

    def list_adverse_events(self, limit: int = 100) -> list[dict[str, Any]]:
        return self._list_entities("adverse_event", limit=limit)

    def record_assessment(
        self, participant_id: str, instrument_id: str, responses: list[int]
    ) -> dict[str, Any]:
        aid = uuid.uuid4().hex[:16]
        data = {
            "assessment_id": aid,
            "participant_id": participant_id,
            "instrument_id": instrument_id,
            "responses": responses,
            "score": sum(responses),
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        self._store("assessment", aid, data)
        return data

    def list_instruments(self, domain: str | None = None) -> list[dict[str, Any]]:
        return []

    def get_instrument(self, instrument_id: str) -> dict[str, Any] | None:
        return None

    def score_instrument(self, instrument_id: str, responses: list[int]) -> dict[str, Any]:
        return {"instrument_id": instrument_id, "score": sum(responses)}

    def register_compliance(self, study_id: str, region: str) -> dict[str, Any]:
        key = f"{study_id}_{region}"
        data = {
            "study_id": study_id,
            "region": region,
            "status": "registered",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("compliance", key, data)
        return data

    def update_compliance_status(
        self, study_id: str, requirement: str, status: str
    ) -> dict[str, Any]:
        key = f"{study_id}_{requirement}"
        data = {
            "study_id": study_id,
            "requirement": requirement,
            "status": status,
            "updated_at": datetime.now(UTC).isoformat(),
        }
        self._store("compliance_status", key, data)
        return data

    def get_compliance_report(self, study_id: str) -> dict[str, Any]:
        return {"study_id": study_id, "requirements": [], "status": "pending"}

    def get_audit_trail(self, study_id: str) -> list[dict[str, Any]]:
        return []
