# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for GDPR-compliant data collection."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fluctara.datacollection.engine import DataCollectionEngine

router = APIRouter(prefix="/api/v1/data", tags=["data"])

_engine: DataCollectionEngine | None = None


def _lazy() -> DataCollectionEngine:
    global _engine
    if _engine is None:
        _engine = DataCollectionEngine()
    return _engine


class ConsentRequest(BaseModel):
    user_id: str
    purpose: str
    ip_address: str = ""


class OutcomeRequest(BaseModel):
    user_id: str
    session_id: str
    protocol_id: str
    pre_score: float | None = None
    post_score: float | None = None
    biometrics: dict = Field(default_factory=dict)


class ReportRequest(BaseModel):
    user_id: str
    session_id: str | None = None
    mood: int | None = Field(None, ge=1, le=10)
    stress: int | None = Field(None, ge=1, le=10)
    energy: int | None = Field(None, ge=1, le=10)
    sleep_quality: int | None = Field(None, ge=1, le=10)
    pain_level: int | None = Field(None, ge=0, le=10)
    notes: str = ""


@router.post("/consent/grant")
def grant_consent(req: ConsentRequest):
    c = _lazy().grant_consent(req.user_id, req.purpose, req.ip_address)
    return asdict(c)


@router.post("/consent/revoke")
def revoke_consent(req: ConsentRequest):
    ok = _lazy().revoke_consent(req.user_id, req.purpose)
    if not ok:
        raise HTTPException(404, "Active consent not found")
    return {"revoked": True}


@router.get("/consent/{user_id}")
def get_consents(user_id: str):
    return {"consents": _lazy().get_consents(user_id)}


@router.get("/consent/{user_id}/check/{purpose}")
def check_consent(user_id: str, purpose: str):
    return {"has_consent": _lazy().has_consent(user_id, purpose)}


@router.post("/outcomes")
def record_outcome(req: OutcomeRequest):
    o = _lazy().record_outcome(
        req.user_id, req.session_id, req.protocol_id, req.pre_score, req.post_score, req.biometrics
    )
    return asdict(o)


@router.get("/outcomes/{user_id}")
def get_outcomes(user_id: str, limit: int = 50):
    return {"outcomes": _lazy().get_outcomes(user_id, limit)}


@router.post("/reports")
def submit_report(req: ReportRequest):
    r = _lazy().submit_report(
        req.user_id,
        req.session_id,
        req.mood,
        req.stress,
        req.energy,
        req.sleep_quality,
        req.pain_level,
        req.notes,
    )
    return asdict(r)


@router.get("/reports/{user_id}")
def get_reports(user_id: str, limit: int = 50):
    return {"reports": _lazy().get_reports(user_id, limit)}


@router.get("/export/{user_id}")
def export_data(user_id: str, fmt: str = "json"):
    return _lazy().export_user_data(user_id, fmt)


@router.delete("/user/{user_id}")
def delete_user_data(user_id: str):
    return _lazy().delete_user_data(user_id)
