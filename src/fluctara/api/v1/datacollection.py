# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Datacollection
"""REST endpoints for GDPR-compliant data collection — ORM-backed."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import ListLimit, get_current_user_id
from fluctara.api.v1.privacy import get_rights_store, require_biometric_choice
from fluctara.datacollection.orm_store import ORMDataCollectionStore
from fluctara.db.deps import Session, get_db
from fluctara.privacy.consent_proof import datacollection_proof
from fluctara.privacy.rights import RightsJobStore

router = APIRouter(prefix="/api/v1/data", tags=["data"])


def _engine(db: Session = Depends(get_db)) -> ORMDataCollectionStore:
    return ORMDataCollectionStore(db=db)


class ConsentRequest(BaseModel):
    purpose: str
    ip_address: str = ""


class OutcomeRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    session_id: str
    protocol_id: str
    pre_score: float | None = None
    post_score: float | None = None
    biometrics: dict[str, Any] = Field(default_factory=dict)


class ReportRequest(BaseModel):
    session_id: str | None = None
    mood: int | None = Field(None, ge=1, le=10)
    stress: int | None = Field(None, ge=1, le=10)
    energy: int | None = Field(None, ge=1, le=10)
    sleep_quality: int | None = Field(None, ge=1, le=10)
    pain_level: int | None = Field(None, ge=0, le=10)
    notes: str = ""


@router.post("/consent/grant")
def grant_consent(
    req: ConsentRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMDataCollectionStore = Depends(_engine),
) -> Any:
    return eng.grant_consent(user_id, req.purpose, req.ip_address)


@router.post("/consent/revoke")
def revoke_consent(
    req: ConsentRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMDataCollectionStore = Depends(_engine),
) -> Any:
    ok = eng.revoke_consent_by_purpose(user_id, req.purpose)
    if not ok:
        raise HTTPException(404, "Active consent not found")
    return {"revoked": True}


@router.get("/consent")
def get_consents(
    user_id: str = Depends(get_current_user_id),
    eng: ORMDataCollectionStore = Depends(_engine),
) -> Any:
    return {"consents": eng.get_consents(user_id)}


@router.get("/consent/check/{purpose}")
def check_consent(
    purpose: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMDataCollectionStore = Depends(_engine),
) -> Any:
    return {"has_consent": eng.has_consent(user_id, purpose)}


@router.post("/outcomes")
def record_outcome(
    req: OutcomeRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMDataCollectionStore = Depends(_engine),
) -> Any:
    """Record the caller's session outcome; readings in ``biometrics`` need the choice."""
    if req.biometrics:
        require_biometric_choice(user_id)
    return eng.record_outcome(
        user_id,
        req.session_id,
        req.protocol_id,
        req.pre_score,
        req.post_score,
        req.biometrics,
    )


@router.get("/outcomes")
def get_outcomes(
    limit: ListLimit = 50,
    user_id: str = Depends(get_current_user_id),
    eng: ORMDataCollectionStore = Depends(_engine),
) -> Any:
    """The caller's recorded outcomes, up to ``limit`` (1–200)."""
    return {"outcomes": eng.get_outcomes(user_id, limit)}


@router.post("/reports")
def submit_report(
    req: ReportRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMDataCollectionStore = Depends(_engine),
) -> Any:
    return eng.submit_report(
        user_id,
        req.session_id,
        req.mood,
        req.stress,
        req.energy,
        req.sleep_quality,
        req.pain_level,
        req.notes,
    )


@router.get("/reports")
def get_reports(
    limit: ListLimit = 50,
    user_id: str = Depends(get_current_user_id),
    eng: ORMDataCollectionStore = Depends(_engine),
) -> Any:
    """The caller's self-reports, up to ``limit`` (1–200)."""
    return {"reports": eng.get_reports(user_id, limit)}


@router.get("/export")
def export_data(
    fmt: str = "json",
    user_id: str = Depends(get_current_user_id),
    eng: ORMDataCollectionStore = Depends(_engine),
) -> Any:
    return eng.export_user_data(user_id, fmt)


@router.delete("/user")
def delete_user_data(
    user_id: str = Depends(get_current_user_id),
    eng: ORMDataCollectionStore = Depends(_engine),
    rights: RightsJobStore = Depends(get_rights_store),
) -> Any:
    """Erase the caller's data-collection records, keeping a minimised proof of each consent.

    Before the consents are deleted, each decision is kept as a consent proof (keyed account
    hash, purpose, notice version, decision and withdrawal times; no IP address) for three years
    (``RET-CONSENT-PROOF``), as an account erasure does.
    """
    proofs = [datacollection_proof(consent) for consent in eng.get_consents(user_id)]
    kept = rights.retain_consent_proofs(
        user_id, f"datacollection-delete-{uuid.uuid4().hex}", proofs
    )
    result = eng.delete_user_data(user_id)
    return {**result, "consent_proofs_retained": kept}
