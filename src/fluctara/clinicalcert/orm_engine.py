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

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMClinicalCertEngine(PersistentEngineMixin):
    _engine_name = "clinicalcert"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_submission(self, user_id: str, protocol_id: str, body: str = "") -> dict:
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

    def get_submission(self, submission_id: str) -> dict | None:
        return self._load("submission", submission_id)

    def list_submissions(self, user_id: str | None = None, limit: int = 50) -> list[dict]:
        return self._list_entities("submission", user_id=user_id, limit=limit)

    def register_trial(self, title: str, sponsor: str, phase: int = 1) -> dict:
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

    def get_trial(self, trial_id: str) -> dict | None:
        return self._load("trial", trial_id)

    def add_insurance_code(self, code: str, description: str, category: str = "") -> dict:
        data = {
            "code": code,
            "description": description,
            "category": category,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("insurance_code", code, data)
        return data

    def list_insurance_codes(self, limit: int = 100) -> list[dict]:
        return self._list_entities("insurance_code", limit=limit)
