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
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.protocols.engine import TinnitusProtocol, VagusMode


class ORMClinicalProtocolEngine(PersistentEngineMixin):
    """Clinical protocol engine with persistent session state.

    Stores gamma, vagus, HRV, and tinnitus session records so they survive restarts.
    Audio generation (numpy/Rust) stays in the original ClinicalProtocolEngine.
    """

    _engine_name = "protocols"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    # --- Per-protocol sessions (legacy) ---

    def start_gamma_session(self, duration_min: int = 60) -> dict[str, Any]:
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

    def start_vagus_session(
        self, mode: str = "ssp_inspired", duration_min: int = 30
    ) -> dict[str, Any]:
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

    def start_hrv_session(self, target_hz: float = 0.1, duration_min: int = 20) -> dict[str, Any]:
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

    def end_session(self, protocol_type: str, session_id: str) -> dict[str, Any] | None:
        s = self._load(f"{protocol_type}_session", session_id)
        if not s:
            return None
        s["status"] = "completed"
        s["ended_at"] = datetime.now(UTC).isoformat()
        self._store(f"{protocol_type}_session", session_id, s)
        return s

    def get_session(self, protocol_type: str, session_id: str) -> dict[str, Any] | None:
        return self._load(f"{protocol_type}_session", session_id)

    def list_sessions_by_type(self, protocol_type: str, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities(f"{protocol_type}_session", limit=limit)

    # --- Generic sessions (used by API start/stop/list) ---

    def start_session(
        self, protocol_type: str, config: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        sid = uuid.uuid4().hex[:16]
        data = {
            "session_id": sid,
            "protocol_type": protocol_type,
            "config": config or {},
            "started_at": datetime.now(UTC).isoformat(),
            "ended_at": None,
            "entrainment_strength": 0.0,
            "compliance_score": 0.0,
            "coherence_avg": 0.0,
            "coherence_peak": 0.0,
            "notes": "",
        }
        self._store("protocol_session", sid, data)
        return data

    def stop_session(self, session_id: str) -> dict[str, Any] | None:
        s = self._load("protocol_session", session_id)
        if not s:
            return None
        s["ended_at"] = datetime.now(UTC).isoformat()
        self._store("protocol_session", session_id, s)
        return s

    def list_sessions(self, limit: int = 20) -> list[dict[str, Any]]:
        return self._list_entities("protocol_session", limit=limit)

    def get_protocol_info(self, protocol_type: str) -> dict[str, Any]:
        protocols = {
            "gamma": {
                "name": "40Hz Gamma Stimulation",
                "duration_minutes": 60,
                "frequency": "daily",
                "references": [
                    "Iaccarino et al., Nature 2016",
                    "Martorell et al., Cell 2019",
                ],
                "contraindications": [
                    "Photosensitive epilepsy",
                    "Severe hearing impairment",
                ],
            },
            "vagus": {
                "name": "Vagus Nerve Audio Stimulation",
                "duration_minutes": 30,
                "references": ["Porges, Polyvagal Theory 2011"],
                "modes": [m.value for m in VagusMode],
            },
            "hrv": {
                "name": "HRV Coherence Training",
                "duration_minutes": 20,
                "references": ["McCraty et al., HeartMath Institute"],
                "target_coherence_hz": 0.1,
            },
            "tinnitus": {
                "name": "Tinnitus Management Suite",
                "duration_minutes": 30,
                "protocols": [p.value for p in TinnitusProtocol],
                "references": ["Okamoto et al., PNAS 2010"],
            },
        }
        return protocols.get(protocol_type, {"error": "unknown protocol"})
