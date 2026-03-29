# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Datacollection
"""REST endpoints for GDPR-compliant data collection � ORM-backed."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.datacollection.orm_engine import ORMDataCollectionEngine
from fluctara.db.deps import Session, get_db

router = APIRouter(prefix="/api/v1/data", tags=["data"])


def _engine(db: Session = Depends(get_db)) -> ORMDataCollectionEngine:
    return ORMDataCollectionEngine(db=db)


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
    biometrics: dict[str, Any] = Field(default_factory=dict)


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
def grant_consent(req: ConsentRequest, eng: ORMDataCollectionEngine = Depends(_engine)) -> Any:
    return eng.grant_consent(req.user_id, req.purpose, req.ip_address)


@router.post("/consent/revoke")
def revoke_consent(req: ConsentRequest, eng: ORMDataCollectionEngine = Depends(_engine)) -> Any:
    ok = eng.revoke_consent_by_purpose(req.user_id, req.purpose)
    if not ok:
        raise HTTPException(404, "Active consent not found")
    return {"revoked": True}


@router.get("/consent/{user_id}")
def get_consents(user_id: str, eng: ORMDataCollectionEngine = Depends(_engine)) -> Any:
    return {"consents": eng.get_consents(user_id)}


@router.get("/consent/{user_id}/check/{purpose}")
def check_consent(
    user_id: str,
    purpose: str,
    eng: ORMDataCollectionEngine = Depends(_engine),
) -> Any:
    return {"has_consent": eng.has_consent(user_id, purpose)}


@router.post("/outcomes")
def record_outcome(req: OutcomeRequest, eng: ORMDataCollectionEngine = Depends(_engine)) -> Any:
    return eng.record_outcome(
        req.user_id,
        req.session_id,
        req.protocol_id,
        req.pre_score,
        req.post_score,
        req.biometrics,
    )


@router.get("/outcomes/{user_id}")
def get_outcomes(
    user_id: str,
    limit: int = 50,
    eng: ORMDataCollectionEngine = Depends(_engine),
) -> Any:
    return {"outcomes": eng.get_outcomes(user_id, limit)}


@router.post("/reports")
def submit_report(req: ReportRequest, eng: ORMDataCollectionEngine = Depends(_engine)) -> Any:
    return eng.submit_report(
        req.user_id,
        req.session_id,
        req.mood,
        req.stress,
        req.energy,
        req.sleep_quality,
        req.pain_level,
        req.notes,
    )


@router.get("/reports/{user_id}")
def get_reports(
    user_id: str,
    limit: int = 50,
    eng: ORMDataCollectionEngine = Depends(_engine),
) -> Any:
    return {"reports": eng.get_reports(user_id, limit)}


@router.get("/export/{user_id}")
def export_data(
    user_id: str,
    fmt: str = "json",
    eng: ORMDataCollectionEngine = Depends(_engine),
) -> Any:
    return eng.export_user_data(user_id, fmt)


@router.delete("/user/{user_id}")
def delete_user_data(user_id: str, eng: ORMDataCollectionEngine = Depends(_engine)) -> Any:
    return eng.delete_user_data(user_id)
