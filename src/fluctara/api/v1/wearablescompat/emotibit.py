# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EmotiBit Compatibility Routes
"""EmotiBit compatibility routes under ``/api/v2/emotibit``.

Only a simulated EmotiBit can be connected; the device and every reading belong to the
bearer-token subject. A route that needs a connected device answers 400 without one.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from fluctara.api.v1.deps import get_current_user_id
from fluctara.devices.wearables_compat import get_wearables_compat_service
from fluctara.refusals import refusal_detail

emotibit_router = APIRouter(prefix="/api/v2/emotibit", tags=["EmotiBit Biometrics"])


@emotibit_router.get("/status")
def get_emotibit_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report the caller's EmotiBit connection and buffer sizes."""
    return get_wearables_compat_service().emotibit.status(user_id)


@emotibit_router.post("/connect/simulated")
def connect_emotibit_simulated(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Connect a simulated EmotiBit for the caller."""
    return get_wearables_compat_service().emotibit.connect_simulated(user_id)


@emotibit_router.get("/discover")
async def discover_emotibit_devices() -> dict[str, Any]:
    """List the simulated EmotiBit the bridge can connect."""
    return await get_wearables_compat_service().emotibit.discover()


@emotibit_router.post("/disconnect")
def disconnect_emotibit(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Disconnect the caller's EmotiBit."""
    return get_wearables_compat_service().emotibit.disconnect(user_id)


@emotibit_router.post("/stream/start")
def start_emotibit_streaming(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Start generating simulated EmotiBit snapshots."""
    try:
        return get_wearables_compat_service().emotibit.start_streaming(user_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "EmotiBit not connected")
        ) from None


@emotibit_router.post("/stream/stop")
def stop_emotibit_streaming(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Stop generating simulated EmotiBit snapshots."""
    try:
        return get_wearables_compat_service().emotibit.stop_streaming(user_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "EmotiBit not connected")
        ) from None


@emotibit_router.get("/snapshot")
def get_emotibit_snapshot(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return the latest simulated EmotiBit snapshot."""
    try:
        return get_wearables_compat_service().emotibit.snapshot(user_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "EmotiBit not connected")
        ) from None


@emotibit_router.get("/snapshots")
def get_emotibit_snapshots(
    minutes: int = Query(60, ge=1, le=1440),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated EmotiBit snapshots from the last minutes."""
    try:
        return get_wearables_compat_service().emotibit.snapshots(user_id, minutes)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "EmotiBit not connected")
        ) from None


@emotibit_router.get("/ppg")
def get_emotibit_ppg(
    seconds: int = Query(60, ge=1, le=300),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated EmotiBit PPG values from the last seconds."""
    try:
        return get_wearables_compat_service().emotibit.ppg(user_id, seconds)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "EmotiBit not connected")
        ) from None


@emotibit_router.get("/eda")
def get_emotibit_eda(
    minutes: int = Query(60, ge=1, le=1440),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated EmotiBit EDA values from the last minutes."""
    try:
        return get_wearables_compat_service().emotibit.eda(user_id, minutes)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "EmotiBit not connected")
        ) from None


@emotibit_router.get("/heart-rate")
def get_emotibit_heart_rate(
    minutes: int = Query(60, ge=1, le=1440),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated EmotiBit heart rate from the last minutes."""
    try:
        return get_wearables_compat_service().emotibit.heart_rate(user_id, minutes)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "EmotiBit not connected")
        ) from None


@emotibit_router.get("/stress")
def get_emotibit_stress(
    minutes: int = Query(60, ge=1, le=1440),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated EmotiBit stress from the last minutes."""
    try:
        return get_wearables_compat_service().emotibit.stress(user_id, minutes)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "EmotiBit not connected")
        ) from None
