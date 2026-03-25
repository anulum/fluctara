# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed clinical protocol engine — persists session state via GenericStore."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMClinicalProtocolEngine(PersistentEngineMixin):
    """Clinical protocol engine with persistent session state.

    Stores gamma, vagus, HRV, and tinnitus session records so they survive restarts.
    Computation (audio generation, coherence scoring) stays in the original engine.
    """

    _engine_name = "protocols"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def start_gamma_session(self, duration_min: int = 60) -> dict:
        sid = uuid.uuid4().hex[:16]
        data = {
            "session_id": sid,
            "protocol": "gamma_40hz",
            "duration_min": duration_min,
            "started_at": datetime.now(UTC).isoformat(),
            "status": "active",
        }
        self._store("gamma_session", sid, data)
        return data

    def start_vagus_session(self, mode: str = "ssp_inspired", duration_min: int = 30) -> dict:
        sid = uuid.uuid4().hex[:16]
        data = {
            "session_id": sid,
            "protocol": "vagus_nerve",
            "mode": mode,
            "duration_min": duration_min,
            "started_at": datetime.now(UTC).isoformat(),
            "status": "active",
        }
        self._store("vagus_session", sid, data)
        return data

    def start_hrv_session(self, target_hz: float = 0.1, duration_min: int = 20) -> dict:
        sid = uuid.uuid4().hex[:16]
        data = {
            "session_id": sid,
            "protocol": "hrv_coherence",
            "target_hz": target_hz,
            "duration_min": duration_min,
            "started_at": datetime.now(UTC).isoformat(),
            "status": "active",
        }
        self._store("hrv_session", sid, data)
        return data

    def end_session(self, protocol_type: str, session_id: str) -> dict | None:
        s = self._load(f"{protocol_type}_session", session_id)
        if not s:
            return None
        s["status"] = "completed"
        s["ended_at"] = datetime.now(UTC).isoformat()
        self._store(f"{protocol_type}_session", session_id, s)
        return s

    def get_session(self, protocol_type: str, session_id: str) -> dict | None:
        return self._load(f"{protocol_type}_session", session_id)

    def list_sessions(self, protocol_type: str, limit: int = 50) -> list[dict]:
        return self._list_entities(f"{protocol_type}_session", limit=limit)
