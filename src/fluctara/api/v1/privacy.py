# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available
"""Privacy API: consent management, data export, deletion, audit log."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter
from pydantic import BaseModel

from fluctara.privacy.engine import AnonymizationLevel, PrivacyEngine

router = APIRouter(prefix="/api/v1/privacy", tags=["privacy"])

_engine = PrivacyEngine()


class ConsentRequest(BaseModel):
    user_id: str
    purpose: str
    granted: bool
    consent_text: str | None = None


class AnonymizeRequest(BaseModel):
    record: dict
    level: str = "pseudonymized"


@router.post("/consent")
async def record_consent(req: ConsentRequest):
    status = _engine.record_consent(req.user_id, req.purpose, req.granted, req.consent_text)
    return asdict(status)


@router.get("/consent/{user_id}")
async def get_consents(user_id: str):
    return [asdict(c) for c in _engine.get_consents(user_id)]


@router.post("/consent/{user_id}/withdraw/{purpose}")
async def withdraw_consent(user_id: str, purpose: str):
    ok = _engine.withdraw_consent(user_id, purpose)
    return {"withdrawn": ok}


@router.get("/export/{user_id}")
async def export_data(user_id: str):
    export = _engine.export_user_data(user_id)
    return asdict(export)


@router.delete("/data/{user_id}")
async def delete_data(user_id: str):
    result = _engine.delete_user_data(user_id)
    return result


@router.post("/anonymize")
async def anonymize(req: AnonymizeRequest):
    level = AnonymizationLevel(req.level)
    return _engine.anonymize_record(req.record, level)


@router.get("/audit/{user_id}")
async def audit_log(user_id: str, limit: int = 100):
    return [asdict(a) for a in _engine.get_audit_log(user_id, limit)]
