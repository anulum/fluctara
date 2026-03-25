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

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMClinicalValidationEngine(PersistentEngineMixin):
    _engine_name = "clinicalvalidation"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_study(self, title: str, principal_investigator: str, arm_count: int = 2) -> dict:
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

    def get_study(self, study_id: str) -> dict | None:
        return self._load("study", study_id)

    def list_studies(self, limit: int = 50) -> list[dict]:
        return self._list_entities("study", limit=limit)

    def enroll_participant(self, study_id: str, user_id: str, arm: str = "control") -> dict:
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

    def list_participants(self, user_id: str | None = None, limit: int = 100) -> list[dict]:
        return self._list_entities("participant", user_id=user_id, limit=limit)

    def report_adverse_event(
        self, study_id: str, participant_id: str, severity: str, description: str
    ) -> dict:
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

    def list_adverse_events(self, limit: int = 100) -> list[dict]:
        return self._list_entities("adverse_event", limit=limit)
