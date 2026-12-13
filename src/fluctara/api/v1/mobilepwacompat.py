# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mobile/PWA Compatibility
"""Standalone-compatible Phase 19 mobile/PWA routes."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from sqlalchemy.orm import Session

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import get_db
from fluctara.mobile.pwa import PwaDevices
from fluctara.mobile.suite import MobileNotFoundError, MobilePlatform

router = APIRouter(prefix="/api/v3/mobile-pwa", tags=["mobile-pwa"])
_ASSETS = Path(__file__).resolve().parents[2] / "static" / "mobile"
_MANIFEST = (_ASSETS / "manifest.webmanifest").read_bytes()
_PRESETS = (_ASSETS / "presets.json").read_bytes()
_WORKER = (_ASSETS / "worker.js").read_text(encoding="utf-8")
_DOCUMENT = TypeAdapter(dict[str, Any])


class DeviceRequest(BaseModel):
    """Register a client device. Omit the token to clear a previous registration's token."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    device_id: str = Field(min_length=1, max_length=256)
    platform: MobilePlatform
    push_token: str | None = Field(default=None, min_length=1, max_length=4096)


@router.get("/manifest.json")
def get_pwa_manifest() -> dict[str, Any]:
    """Return the installed timer's manifest, icon, launch URL and narrow offline scope."""
    return _DOCUMENT.validate_json(_MANIFEST)


@router.get("/service-worker.js", response_class=PlainTextResponse)
def get_service_worker() -> PlainTextResponse:
    """Serve the same worker as the timer with scope limited to its public resources."""
    return PlainTextResponse(
        _WORKER,
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/static/mobile/", "Cache-Control": "no-cache"},
    )


@router.get("/config")
def get_mobile_config() -> dict[str, Any]:
    """Describe local timer support and distinguish device registration from push delivery."""
    return {
        "version": "1.0.0",
        "api_version": "v3",
        "features": {
            "offline_mode": True,
            "push_notifications": False,
            "biometric_auth": False,
            "haptic_feedback": False,
        },
    }


@router.get("/health")
def mobile_health_check() -> dict[str, Any]:
    """Report the same UTC instant as epoch seconds and whole-second ISO text."""
    now = datetime.now(UTC)
    return {
        "status": "healthy",
        "timestamp": now.timestamp(),
        "server_time": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


@router.post("/register-device")
def register_mobile_device(
    request: DeviceRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Register one device per account, platform and client ID and return its native ID."""
    try:
        registration = PwaDevices(db).register_client(
            user_id, request.platform, request.device_id, request.push_token
        )
    except MobileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Device not found") from exc
    return {
        "success": True,
        "device_id": request.device_id,
        "platform": request.platform.value,
        "registration_id": registration,
        "push_token_registered": request.push_token is not None,
    }


@router.get("/quick-session")
def get_quick_session_options() -> dict[str, Any]:
    """Return the quick timer presets available offline, with durations in seconds."""
    return _DOCUMENT.validate_json(_PRESETS)
