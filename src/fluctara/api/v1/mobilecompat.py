# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mobile Platform Standalone Compatibility
"""Store a push token for the authenticated account at the standalone mobile endpoint.

POST /api/v3/mobile/device/{device_id}/push-token stores the supplied token
in memory under a per-account lock. Restarting the service drops the tokens.
This endpoint does not validate tokens, deliver push notifications through
APNS or FCM, register devices, synchronise data or connect to HealthKit or
Google Fit. The contract tests cover response shape and request validation.
"""

from __future__ import annotations

from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from fluctara.api.retention import checked, keep_latest
from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v3/mobile", tags=["mobile-platform"])

_LOCK = RLock()
# Device push tokens are namespaced per authenticated account: the path
# ``device_id`` is caller-chosen, so a flat store keyed by it alone would let
# any account overwrite (hijack / clobber) another account's device push
# routing. Keying by the caller first confines each account to its own devices.
_push_tokens: dict[str, dict[str, str]] = {}


class PushTokenRequest(BaseModel):
    """Push notification token for a registered device."""

    push_token: str


@router.post("/device/{device_id}/push-token")
def update_push_token(
    device_id: str,
    request: PushTokenRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Store the push token for this device under the authenticated account."""
    checked({device_id: request.push_token})
    with _LOCK:
        keep_latest(_push_tokens.setdefault(user_id, {}), device_id, request.push_token)
    return {"success": True}


def erase_user_data(user_id: str) -> int:
    """Erase all registered process-memory push tokens for ``user_id``."""
    with _LOCK:
        tokens = _push_tokens.pop(user_id, None)
    return (len(tokens) or 1) if tokens is not None else 0
