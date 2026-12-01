# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Protocol Session Store
"""ORM-backed protocol session store — persists session state via GenericStore."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.protocols.generator import TinnitusProtocol, VagusMode


class ORMProtocolSessionStore(PersistentEngineMixin):
    """Clinical protocol engine with persistent session state.

    Stores gamma, vagus, HRV, and tinnitus session records so they survive restarts.
    Audio generation (numpy/Rust) stays in the original ClinicalProtocolGenerator.
    """

    _engine_name = "protocols"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None):
        """Bind the store to ``db``, or keep sessions in memory without one."""
        self._init_persistent(db)

    # --- Per-protocol sessions (legacy) ---

    def start_gamma_session(self, duration_min: int = 60) -> dict[str, Any]:
        """Record an active 40 Hz gamma session and return it."""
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
        """Record an active vagus session in ``mode`` and return it."""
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
        """Record an active HRV coherence session at ``target_hz`` and return it."""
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
        """Mark a per-protocol session completed; ``None`` when it does not exist."""
        s = self._load(f"{protocol_type}_session", session_id)
        if not s:
            return None
        s["status"] = "completed"
        s["ended_at"] = datetime.now(UTC).isoformat()
        self._store(f"{protocol_type}_session", session_id, s)
        return s

    def get_session(self, protocol_type: str, session_id: str) -> dict[str, Any] | None:
        """Return a per-protocol session, or ``None`` when it does not exist."""
        return self._load(f"{protocol_type}_session", session_id)

    def list_sessions_by_type(self, protocol_type: str, limit: int = 50) -> list[dict[str, Any]]:
        """Return up to ``limit`` per-protocol sessions of ``protocol_type``."""
        return self._list_entities(f"{protocol_type}_session", limit=limit)

    # --- Generic sessions (used by API start/stop/list) ---

    def start_session(
        self,
        protocol_type: str,
        config: dict[str, Any] | None = None,
        owner: str | None = None,
    ) -> dict[str, Any]:
        """Record a generic protocol session owned by ``owner`` and return it."""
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
        self._store("protocol_session", sid, data, user_id=owner)
        return data

    def stop_session(self, session_id: str, owner: str | None = None) -> dict[str, Any] | None:
        """Stamp a generic session's end; ``None`` when it is missing or not ``owner``'s."""
        # A foreign session resolves as a missing one (None -> 404), no oracle;
        # owner=None keeps the unscoped legacy/unit path byte-unchanged.
        s = (
            self._load("protocol_session", session_id)
            if owner is None
            else self._load_owned("protocol_session", session_id, owner)
        )
        if not s:
            return None
        s["ended_at"] = datetime.now(UTC).isoformat()
        self._store("protocol_session", session_id, s)
        return s

    def list_sessions(self, limit: int = 20, owner: str | None = None) -> list[dict[str, Any]]:
        """Return up to ``limit`` generic sessions, only ``owner``'s when one is given."""
        return self._list_entities("protocol_session", user_id=owner, limit=limit)

    def get_protocol_info(self, protocol_type: str) -> dict[str, Any]:
        """Return the reference card of a protocol, or ``{"error": "unknown protocol"}``."""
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
