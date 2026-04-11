# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mobile Platform Standalone Compatibility (Batch E Phase 1)
"""Standalone-compatible /api/v3/mobile/* gap-fill route.

Closes the single Phase 26 mobile platform route reported missing by
the parity audit: POST /api/v3/mobile/device/{device_id}/push-token.
The full Phase 26 mobile platform surface (~13 routes covering device
register, sync queue / batch / status, notifications, HealthKit and
Google Fit integration) is the responsibility of a future
`mobileplatformcompat.py` in Phase 2/3 — this module only fills the
audit-reported gap.

**Caveats (lead first):**
- Closed-form stub. The route accepts a push token, stores it in an
  in-memory dict, and returns success — there is NO real APNS / FCM
  integration, NO token validation, NO real device manager.
- Tests verify SHAPE only (status code, success flag, body
  validation).
- In-memory state with `threading.RLock`; resets on restart.
- Full mobile family (status, register, sync, notifications,
  HealthKit, Google Fit) deferred to Phase 2/3.
"""

from __future__ import annotations

from threading import RLock
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/api/v3/mobile", tags=["mobile-platform"])

_LOCK = RLock()
_push_tokens: dict[str, str] = {}


class PushTokenRequest(BaseModel):
    push_token: str


@router.post("/device/{device_id}/push-token")
def update_push_token(device_id: str, request: PushTokenRequest) -> dict[str, Any]:
    with _LOCK:
        _push_tokens[device_id] = request.push_token
    return {"success": True}
