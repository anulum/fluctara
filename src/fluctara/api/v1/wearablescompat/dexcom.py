# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Dexcom Compatibility Routes
"""Dexcom Share compatibility routes under ``/api/v2/dexcom``.

No Dexcom developer application is registered. The status route says so; connecting and
every data route answer 501; disconnecting is acknowledged because nothing is held.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from fluctara.api.v1.deps import get_current_user_id
from fluctara.devices.wearables_compat import get_wearables_compat_service

dexcom_router = APIRouter(prefix="/api/v2/dexcom", tags=["Dexcom Share CGM"])


@dexcom_router.get("/status")
def get_dexcom_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report that no Dexcom connection exists and what one would need."""
    return get_wearables_compat_service().dexcom.status(user_id)


@dexcom_router.post("/connect")
def connect_dexcom(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Refuse a Dexcom connection with 501; no credentials are read or retained."""
    return get_wearables_compat_service().dexcom.connect(user_id)


@dexcom_router.post("/disconnect")
def disconnect_dexcom(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Acknowledge a Dexcom disconnect; no connection is ever held."""
    return get_wearables_compat_service().dexcom.disconnect(user_id)


@dexcom_router.get("/current")
def get_dexcom_current(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Refuse a current Dexcom reading with 501; no Dexcom data is read."""
    return get_wearables_compat_service().dexcom.current(user_id)


@dexcom_router.get("/readings")
def get_dexcom_readings(
    hours: int = Query(24, ge=1, le=24),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse Dexcom history with 501; no Dexcom data is read."""
    return get_wearables_compat_service().dexcom.readings(user_id, hours)


@dexcom_router.post("/polling/start")
def start_dexcom_polling(
    interval: int = Query(300, ge=60, le=900),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse Dexcom polling with 501; no Dexcom data is read."""
    return get_wearables_compat_service().dexcom.start_polling(user_id, interval)


@dexcom_router.post("/polling/stop")
def stop_dexcom_polling(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Refuse Dexcom polling control with 501; no Dexcom data is read."""
    return get_wearables_compat_service().dexcom.stop_polling(user_id)
