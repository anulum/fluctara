# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Data Collection Standalone Compatibility (Batch D)
"""Standalone-compatible /api/v3/data/* routes.

Ports the 10 data collection routes exposed by `add_phase47_50_endpoints.py`
in the CCW standalone application — consent management, outcome
recording, population statistics, research export, and GDPR deletion.

**Authorisation (lead first):**
Every route sits behind the global authentication middleware. Consent and
outcome records are keyed by the calling account (`_consents[user_id]`,
`_outcomes[user_id]`); the consent check/revoke, outcome read and GDPR delete
routes ignore their decorative `path_user_id` segment and act only on the
caller's own data. ``GET /export`` is likewise confined to the caller's own
outcomes — the standalone origin was single-tenant, so "export all" only ever
meant the one user's data, and pooling every account's identifiable rows
(``user_id`` + measurement value + free-form ``context``) to any authenticated
caller would be a cross-user disclosure. ``GET /statistics`` and
``GET /population/statistics`` return only aggregate counts (no per-account
rows), so they stay ownerless population telemetry.

**Caveats:**
- In-memory consent and outcome store — resets on restart.
- No real consent/outcome persistence, no GDPR audit trail beyond
  returning counts.
- Export returns a flat dict, not a file stream.
- Population statistics stub returns zeros when no data is recorded.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v3/data", tags=["data-v3"])


class ConsentType(StrEnum):
    RESEARCH = "research"
    ANALYTICS = "analytics"
    THIRD_PARTY = "third_party"
    MARKETING = "marketing"


class ExportFormat(StrEnum):
    JSON = "json"
    CSV = "csv"
    NDJSON = "ndjson"


class ConsentRequest(BaseModel):
    consent_type: str
    granted: bool
    duration_days: int | None = Field(None, ge=1, le=3650)


class OutcomeRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    measurement_type: str
    value: float
    scale_min: float = 1.0
    scale_max: float = 10.0
    context: dict[str, Any] = Field(default_factory=dict)


_LOCK = RLock()
_consents: dict[str, dict[str, dict[str, Any]]] = {}
_outcomes: dict[str, list[dict[str, Any]]] = {}


def _parse_consent(value: str) -> ConsentType:
    try:
        return ConsentType(value)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid consent type: {value}") from exc


def _has_active_consent(user_id: str, consent_type: ConsentType) -> bool:
    with _LOCK:
        user_consents = _consents.get(user_id, {})
        entry = user_consents.get(consent_type.value)
    if entry is None or not entry["granted"]:
        return False
    expires_at = entry.get("expires_at")
    if expires_at is None:
        return True
    return datetime.now(UTC) < datetime.fromisoformat(expires_at)


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@router.get("/status")
def data_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    with _LOCK:
        users_with_consent = len(_consents)
        total_outcomes = sum(len(v) for v in _outcomes.values())
    return {
        "service": "data-collection",
        "phase": 48,
        "available": True,
        "users_with_consent": users_with_consent,
        "total_outcomes": total_outcomes,
        "supported_consent_types": [c.value for c in ConsentType],
    }


@router.post("/consent")
def record_consent(
    request: ConsentRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    consent_type = _parse_consent(request.consent_type)
    granted_at = datetime.now(UTC)
    expires_at = (
        (granted_at + timedelta(days=request.duration_days)).isoformat()
        if request.duration_days is not None
        else None
    )
    entry = {
        "consent_type": consent_type.value,
        "granted": request.granted,
        "granted_at": granted_at.isoformat(),
        "expires_at": expires_at,
    }
    with _LOCK:
        _consents.setdefault(user_id, {})[consent_type.value] = entry
    return {"recorded": True, "consent_type": consent_type.value, "granted": request.granted}


@router.get("/consent/{path_user_id}")
def check_consent(
    path_user_id: str,
    consent_type: str = Query(...),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    # The path segment is ignored; a caller only ever reads their own consent.
    del path_user_id
    ct = _parse_consent(consent_type)
    granted = _has_active_consent(user_id, ct)
    return {"user_id": user_id, "consent_type": ct.value, "granted": granted}


@router.delete("/consent/{path_user_id}")
def revoke_consent(
    path_user_id: str,
    consent_type: str = Query(...),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    # The path segment is ignored; a caller only ever revokes their own consent.
    del path_user_id
    ct = _parse_consent(consent_type)
    with _LOCK:
        user_consents = _consents.get(user_id, {})
        entry = user_consents.get(ct.value)
        if entry is None:
            return {"revoked": False, "reason": "no consent on record"}
        entry["granted"] = False
        entry["revoked_at"] = datetime.now(UTC).isoformat()
    return {"revoked": True, "consent_type": ct.value}


@router.post("/outcomes")
def record_outcome(
    request: OutcomeRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    # Outcome recording requires active research consent.
    if not _has_active_consent(user_id, ConsentType.RESEARCH):
        return {"recorded": False, "reason": "No consent"}
    outcome_id = f"out_{uuid.uuid4().hex[:12]}"
    entry = {
        "outcome_id": outcome_id,
        "user_id": user_id,
        "measurement_type": request.measurement_type,
        "value": request.value,
        "scale_min": request.scale_min,
        "scale_max": request.scale_max,
        "context": dict(request.context),
        "recorded_at": datetime.now(UTC).isoformat(),
    }
    with _LOCK:
        _outcomes.setdefault(user_id, []).append(entry)
    return {"recorded": True, "outcome_id": outcome_id}


@router.get("/outcomes/{path_user_id}")
def get_outcomes(
    path_user_id: str,
    measurement_type: str | None = None,
    days: int = Query(30, ge=1, le=3650),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    # The path segment is ignored; a caller only ever reads their own outcomes.
    del path_user_id
    cutoff = datetime.now(UTC) - timedelta(days=days)
    with _LOCK:
        user_outcomes = list(_outcomes.get(user_id, ()))
    filtered = []
    for o in user_outcomes:
        if measurement_type and o["measurement_type"] != measurement_type:
            continue
        try:
            recorded = datetime.fromisoformat(o["recorded_at"])
        except ValueError:
            continue
        if recorded >= cutoff:
            filtered.append(o)
    return {"count": len(filtered), "outcomes": filtered}


@router.get("/statistics")
def get_population_stats(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    with _LOCK:
        total_users = len(_outcomes)
        total_outcomes = sum(len(v) for v in _outcomes.values())
    measurement_counts: dict[str, int] = {}
    with _LOCK:
        for user_outcomes in _outcomes.values():
            for o in user_outcomes:
                measurement_counts[o["measurement_type"]] = (
                    measurement_counts.get(o["measurement_type"], 0) + 1
                )
    return {
        "total_users": total_users,
        "total_outcomes": total_outcomes,
        "measurement_distribution": measurement_counts,
    }


@router.get("/export")
def export_research_data(
    days: int = Query(90, ge=1, le=3650),
    format: str = Query("json"),
    include_outcomes: bool = Query(True),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    # A research export is confined to the caller's own outcomes. The standalone
    # origin was single-tenant, so "export all" only ever meant the one user's
    # data; pooling every account's identifiable rows (user_id + value + context)
    # to any authenticated caller would be a cross-user disclosure.
    try:
        fmt = ExportFormat(format)
    except ValueError:
        fmt = ExportFormat.JSON
    cutoff = datetime.now(UTC) - timedelta(days=days)
    with _LOCK:
        own_outcomes = list(_outcomes.get(user_id, ()))
    all_outcomes: list[dict[str, Any]] = []
    for o in own_outcomes:
        try:
            recorded = datetime.fromisoformat(o["recorded_at"])
        except ValueError:
            continue
        if recorded >= cutoff:
            all_outcomes.append(o)
    return {
        "format": fmt.value,
        "days": days,
        "outcome_count": len(all_outcomes) if include_outcomes else 0,
        "outcomes": all_outcomes if include_outcomes else [],
        "exported_at": datetime.now(UTC).isoformat(),
    }


@router.delete("/user/{path_user_id}")
def delete_user_data(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """GDPR-compliant deletion of all user-linked data.

    The path segment is ignored; a caller may only erase their own data.
    """
    del path_user_id
    with _LOCK:
        consent_count = len(_consents.pop(user_id, {}))
        outcome_count = len(_outcomes.pop(user_id, []))
    return {
        "deleted": True,
        "user_id": user_id,
        "consents_removed": consent_count,
        "outcomes_removed": outcome_count,
    }


@router.get("/population/statistics")
def population_statistics(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    with _LOCK:
        total_users = len(_outcomes)
        total_outcomes = sum(len(v) for v in _outcomes.values())
    avg_per_user = total_outcomes / total_users if total_users else 0.0
    return {
        "total_users": total_users,
        "total_sessions": total_outcomes,
        "avg_session_duration": 0.0,
        "most_used_protocols": [],
        "aggregate_outcomes": {
            "avg_outcomes_per_user": round(avg_per_user, 2),
        },
        "note": "Population statistics require sufficient enrolled participants",
    }
