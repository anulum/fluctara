# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Privacy
"""Privacy API: consent management, data export, deletion, audit log — ORM-backed."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.privacy.engine import AnonymizationLevel
from fluctara.privacy.orm_engine import ORMPrivacyEngine

router = APIRouter(prefix="/api/v1/privacy", tags=["privacy"])


def _engine(db: Session = Depends(get_db)) -> ORMPrivacyEngine:
    return ORMPrivacyEngine(db=db)


class ConsentRequest(BaseModel):
    purpose: str
    granted: bool
    consent_text: str | None = None


class AnonymizeRequest(BaseModel):
    record: dict[str, Any]
    level: str = "pseudonymized"


@router.post("/consent")
async def record_consent(
    req: ConsentRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPrivacyEngine = Depends(_engine),
) -> Any:
    status = eng.record_consent(user_id, req.purpose, req.granted, req.consent_text)
    return asdict(status)


@router.get("/consent")
async def get_consents(
    user_id: str = Depends(get_current_user_id),
    eng: ORMPrivacyEngine = Depends(_engine),
) -> Any:
    return [asdict(c) for c in eng.get_consents(user_id)]


@router.post("/consent/withdraw/{purpose}")
async def withdraw_consent(
    purpose: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPrivacyEngine = Depends(_engine),
) -> Any:
    ok = eng.withdraw_consent(user_id, purpose)
    return {"withdrawn": ok}


@router.post("/consent/{user_id}/withdraw/{purpose}")
async def withdraw_consent_for_user(
    user_id: str,
    purpose: str,
    eng: ORMPrivacyEngine = Depends(_engine),
) -> Any:
    """Compatibility alias for explicit-user frontend paths."""
    ok = eng.withdraw_consent(user_id, purpose)
    return {"withdrawn": ok}


@router.get("/export")
async def export_data(
    user_id: str = Depends(get_current_user_id),
    eng: ORMPrivacyEngine = Depends(_engine),
) -> Any:
    export = eng.export_user_data(user_id)
    return asdict(export)


@router.delete("/data")
async def delete_data(
    user_id: str = Depends(get_current_user_id),
    eng: ORMPrivacyEngine = Depends(_engine),
) -> Any:
    return eng.delete_user_data(user_id)


@router.post("/anonymize")
async def anonymize(req: AnonymizeRequest, eng: ORMPrivacyEngine = Depends(_engine)) -> Any:
    level = AnonymizationLevel(req.level)
    return eng.anonymize_record(req.record, level)


@router.get("/audit")
async def audit_log(
    limit: int = 100,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPrivacyEngine = Depends(_engine),
) -> Any:
    return [asdict(a) for a in eng.get_audit_log(user_id, limit)]
