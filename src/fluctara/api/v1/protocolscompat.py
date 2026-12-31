# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol Templates Standalone Compatibility (Batch C)
"""Standalone-compatible /api/v2/protocols/* routes.

Ports the 11 routes exposed by `protocol_templates.py` in the CCW
standalone application — protocol catalogue listing, popular/category/
search filters, session lifecycle with phase advancement.

Built-in protocol library with 9 canonical templates across 6
categories. Session state is tracked in memory and advances
deterministically through each protocol's phase list.

Authorisation (lead first)
--------------------------
Every route sits behind the global authentication middleware. The catalogue
routes (status / list / popular / category / search / categories / a protocol
by id) are static reference data over ``_PROTOCOL_TEMPLATES`` — readable by any
authenticated caller. A **session** is a per-caller resource: ``POST
/session/start/{protocol_id}`` stamps the calling account onto the session it
mints (``_sessions[session_id]["user_id"]``, ignoring any vestigial ``?user_id=``
query — the token is authoritative). Ported from the single-user standalone, the
session read / advance / stop routes originally resolved a session by its path id
alone, so any authenticated caller who learned a session id could read another
account's session (its owner id + protocol + phase state), advance or complete
it, or stop it (tamper / DoS). The ``_owned_session`` resolver below confines
each session to its creator: a session owned by another account is reported as
absent (indistinguishable from a missing id — 404, no existence oracle). Wire
responses are unchanged (the record already carries ``user_id``).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from fluctara.api.retention import AccountRecords
from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v2/protocols", tags=["protocols-v2"])


class ProtocolCategory(StrEnum):
    """Catalogue categories accepted by the category filter."""

    RELAXATION = "relaxation"
    FOCUS = "focus"
    SLEEP = "sleep"
    MEDITATION = "meditation"
    RECOVERY = "recovery"
    COGNITIVE = "cognitive"


_PROTOCOL_TEMPLATES: dict[str, dict[str, Any]] = {
    "alpha_relax": {
        "protocol_id": "alpha_relax",
        "name": "Alpha Relaxation",
        "category": ProtocolCategory.RELAXATION.value,
        "duration_sec": 1500,
        "phases": [
            {"name": "settle", "duration_sec": 180, "frequency_hz": 12.0},
            {"name": "alpha_hold", "duration_sec": 900, "frequency_hz": 10.0},
            {"name": "integration", "duration_sec": 420, "frequency_hz": 8.5},
        ],
        "tags": ["alpha", "relaxation", "stress_relief"],
        "popularity": 92,
        "description": "Classic alpha entrainment for stress reduction.",
    },
    "deep_focus": {
        "protocol_id": "deep_focus",
        "name": "Deep Focus",
        "category": ProtocolCategory.FOCUS.value,
        "duration_sec": 1800,
        "phases": [
            {"name": "ramp", "duration_sec": 240, "frequency_hz": 12.0},
            {"name": "peak_focus", "duration_sec": 1200, "frequency_hz": 15.0},
            {"name": "wind_down", "duration_sec": 360, "frequency_hz": 11.0},
        ],
        "tags": ["beta", "focus", "work"],
        "popularity": 85,
        "description": "Sustained beta entrainment for deep work.",
    },
    "sleep_onset": {
        "protocol_id": "sleep_onset",
        "name": "Sleep Onset",
        "category": ProtocolCategory.SLEEP.value,
        "duration_sec": 2400,
        "phases": [
            {"name": "wind_down", "duration_sec": 600, "frequency_hz": 8.0},
            {"name": "theta_drift", "duration_sec": 900, "frequency_hz": 4.0},
            {"name": "delta_hold", "duration_sec": 900, "frequency_hz": 2.0},
        ],
        "tags": ["sleep", "delta", "insomnia"],
        "popularity": 78,
        "description": "Guided descent into sleep via delta entrainment.",
    },
    "theta_meditation": {
        "protocol_id": "theta_meditation",
        "name": "Theta Meditation",
        "category": ProtocolCategory.MEDITATION.value,
        "duration_sec": 2100,
        "phases": [
            {"name": "settle", "duration_sec": 300, "frequency_hz": 9.0},
            {"name": "theta_hold", "duration_sec": 1500, "frequency_hz": 6.0},
            {"name": "return", "duration_sec": 300, "frequency_hz": 10.0},
        ],
        "tags": ["theta", "meditation", "mindfulness"],
        "popularity": 70,
        "description": "Sustained theta for deep meditative states.",
    },
    "parasympathetic_recovery": {
        "protocol_id": "parasympathetic_recovery",
        "name": "Parasympathetic Recovery",
        "category": ProtocolCategory.RECOVERY.value,
        "duration_sec": 1200,
        "phases": [
            {"name": "rest", "duration_sec": 600, "frequency_hz": 6.0},
            {"name": "vagal_tone", "duration_sec": 600, "frequency_hz": 5.0},
        ],
        "tags": ["recovery", "hrv", "vagal"],
        "popularity": 55,
        "description": "HRV-guided parasympathetic recovery protocol.",
    },
    "gamma_cognition": {
        "protocol_id": "gamma_cognition",
        "name": "Gamma Cognition",
        "category": ProtocolCategory.COGNITIVE.value,
        "duration_sec": 1200,
        "phases": [
            {"name": "warm_up", "duration_sec": 180, "frequency_hz": 20.0},
            {"name": "gamma_burst", "duration_sec": 900, "frequency_hz": 40.0},
            {"name": "integration", "duration_sec": 120, "frequency_hz": 15.0},
        ],
        "tags": ["gamma", "cognition", "memory"],
        "popularity": 60,
        "description": "40 Hz gamma stimulation for cognitive enhancement.",
    },
    "quick_calm": {
        "protocol_id": "quick_calm",
        "name": "Quick Calm",
        "category": ProtocolCategory.RELAXATION.value,
        "duration_sec": 600,
        "phases": [
            {"name": "settle", "duration_sec": 120, "frequency_hz": 11.0},
            {"name": "alpha_hold", "duration_sec": 420, "frequency_hz": 10.0},
            {"name": "return", "duration_sec": 60, "frequency_hz": 9.0},
        ],
        "tags": ["quick", "alpha", "stress_relief"],
        "popularity": 88,
        "description": "10-minute alpha session for rapid stress relief.",
    },
    "morning_energizer": {
        "protocol_id": "morning_energizer",
        "name": "Morning Energizer",
        "category": ProtocolCategory.FOCUS.value,
        "duration_sec": 900,
        "phases": [
            {"name": "activation", "duration_sec": 300, "frequency_hz": 15.0},
            {"name": "peak", "duration_sec": 480, "frequency_hz": 20.0},
            {"name": "stabilise", "duration_sec": 120, "frequency_hz": 14.0},
        ],
        "tags": ["beta", "morning", "energy"],
        "popularity": 72,
        "description": "High-beta protocol for morning activation.",
    },
    "pre_sleep_wind_down": {
        "protocol_id": "pre_sleep_wind_down",
        "name": "Pre-Sleep Wind Down",
        "category": ProtocolCategory.SLEEP.value,
        "duration_sec": 1500,
        "phases": [
            {"name": "calm", "duration_sec": 600, "frequency_hz": 8.0},
            {"name": "theta_approach", "duration_sec": 900, "frequency_hz": 5.0},
        ],
        "tags": ["sleep", "evening", "theta"],
        "popularity": 65,
        "description": "Evening theta protocol for sleep preparation.",
    },
}


_LOCK = RLock()
_sessions = AccountRecords[str, dict[str, Any]](lambda _, session: session["user_id"])


def _now_iso() -> str:
    """Return a UTC timestamp for a session transition."""
    return datetime.now(UTC).isoformat()


def _owned_session(session_id: str, user_id: str) -> dict[str, Any] | None:
    """Resolve a session under the caller-held lock without revealing other owners."""
    session = _sessions.get(session_id)
    if session is None or session["user_id"] != user_id:
        return None
    return session


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@router.get("/status")
def get_protocol_status() -> dict[str, Any]:
    """Report the built-in template count and supported categories."""
    return {
        "service": "protocol_templates",
        "status": "operational",
        "version": "1.0.0",
        "total_protocols": len(_PROTOCOL_TEMPLATES),
        "categories": [c.value for c in ProtocolCategory],
    }


@router.get("/list")
def list_all_protocols() -> dict[str, Any]:
    """List all built-in protocol templates in catalogue order."""
    return {
        "protocols": list(_PROTOCOL_TEMPLATES.values()),
        "total": len(_PROTOCOL_TEMPLATES),
    }


@router.get("/popular")
def get_popular_protocols(limit: int = Query(10, ge=1, le=50)) -> dict[str, Any]:
    """Return up to 50 templates by descending popularity, with ten by default."""
    sorted_protocols = sorted(
        _PROTOCOL_TEMPLATES.values(),
        key=lambda p: -int(p["popularity"]),
    )
    return {"protocols": sorted_protocols[:limit]}


@router.get("/category/{category}")
def get_protocols_by_category(category: str) -> dict[str, Any]:
    """Filter by case-insensitive category name or return 400 for an unknown name."""
    try:
        cat = ProtocolCategory(category.lower())
    except ValueError as exc:
        raise HTTPException(400, f"Invalid category: {category}") from exc
    filtered = [p for p in _PROTOCOL_TEMPLATES.values() if p["category"] == cat.value]
    return {"category": cat.value, "protocols": filtered}


@router.get("/search")
def search_protocols(q: str = Query(..., min_length=2)) -> dict[str, Any]:
    """Match at least two characters against template names, descriptions and tags."""
    lowered = q.lower()
    results = [
        p
        for p in _PROTOCOL_TEMPLATES.values()
        if lowered in p["name"].lower()
        or lowered in p["description"].lower()
        or any(lowered in tag for tag in p["tags"])
    ]
    return {"query": q, "results": results}


@router.get("/categories")
def get_categories() -> dict[str, Any]:
    """Count templates in every category, including empty categories."""
    counts: dict[str, int] = {c.value: 0 for c in ProtocolCategory}
    for protocol in _PROTOCOL_TEMPLATES.values():
        counts[protocol["category"]] += 1
    return {
        "categories": [
            {
                "id": c.value,
                "name": c.value.replace("_", " ").title(),
                "count": counts[c.value],
            }
            for c in ProtocolCategory
        ]
    }


@router.get("/{protocol_id}")
def get_protocol(protocol_id: str) -> dict[str, Any]:
    """Look up a template by its exact identifier or return 404."""
    protocol = _PROTOCOL_TEMPLATES.get(protocol_id)
    if protocol is None:
        raise HTTPException(404, f"Protocol not found: {protocol_id}")
    return protocol


@router.post("/session/start/{protocol_id}")
def start_protocol_session(
    protocol_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Start a process-local session at phase zero for the authenticated account."""
    protocol = _PROTOCOL_TEMPLATES.get(protocol_id)
    if protocol is None:
        raise HTTPException(404, f"Protocol not found: {protocol_id}")
    session_id = f"psess_{uuid.uuid4().hex[:12]}"
    session = {
        "session_id": session_id,
        "protocol_id": protocol_id,
        "user_id": user_id,
        "current_phase_index": 0,
        "current_phase": protocol["phases"][0],
        "total_phases": len(protocol["phases"]),
        "status": "active",
        "started_at": _now_iso(),
        "stopped_at": None,
    }
    with _LOCK:
        _sessions[session_id] = session
        return session.copy()


@router.get("/session/{session_id}")
def get_session_state(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Read the current phase and status of a session owned by the caller."""
    with _LOCK:
        session = _owned_session(session_id, user_id)
        if session is None:
            raise HTTPException(404, f"Session not found: {session_id}")
        return session.copy()


@router.post("/session/{session_id}/next")
def advance_session_phase(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Advance one phase or complete the final phase. Ended sessions stay unchanged."""
    with _LOCK:
        session = _owned_session(session_id, user_id)
        if session is None:
            raise HTTPException(404, f"Session not found: {session_id}")
        if session["status"] != "active":
            return session.copy()
        protocol = _PROTOCOL_TEMPLATES[session["protocol_id"]]
        next_index = int(session["current_phase_index"]) + 1
        if next_index >= len(protocol["phases"]):
            session["status"] = "completed"
            session["current_phase"] = None
            session["stopped_at"] = _now_iso()
        else:
            session["current_phase_index"] = next_index
            session["current_phase"] = protocol["phases"][next_index]
        return session.copy()


@router.post("/session/{session_id}/stop")
def stop_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Stop an active session once, preserving the phase and the first end time."""
    with _LOCK:
        session = _owned_session(session_id, user_id)
        if session is None:
            raise HTTPException(404, f"Session not found: {session_id}")
        if session["status"] == "active":
            session["status"] = "stopped"
            session["stopped_at"] = _now_iso()
        return session.copy()


def erase_user_data(user_id: str) -> int:
    """Erase all process-memory protocol sessions owned by ``user_id``."""
    with _LOCK:
        owned = _sessions.keys_for(user_id)
        for sid in owned:
            del _sessions[sid]
        return len(owned)
