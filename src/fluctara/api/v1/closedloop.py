# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closedloop
"""REST routes for the closed-loop coordinator, one loop per account.

Each route acts on the caller's own coordinator, which is the same instance the WebSocket
handler and the caller's session orchestrator use, so the status describes that account's
adaptation and no one else's.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from fluctara.api.v1.deps import ListLimit, get_current_user_id
from fluctara.closedloop.provider import get_coordinator

router = APIRouter(prefix="/api/v1/closedloop", tags=["closedloop"])


@router.post("/start")
def start_closedloop(user_id: str = Depends(get_current_user_id)) -> Any:
    """Start the caller's closed loop; 503 when the compiled engine is absent."""
    coord = get_coordinator(user_id)
    try:
        from fluctara.biometrics.processing import BiometricsAnalyzer, ClosedLoopController

        # Configure both engines so ingested HRV/EEG actually drive the rules.
        coord.configure(loop_engine=ClosedLoopController(), bio=BiometricsAnalyzer())
    except RuntimeError:
        raise HTTPException(503, "Rust engine not available") from None
    coord.start()
    return {"status": "started"}


@router.post("/stop")
def stop_closedloop(user_id: str = Depends(get_current_user_id)) -> Any:
    """Stop the caller's closed loop."""
    coord = get_coordinator(user_id)
    coord.stop()
    return {"status": "stopped"}


@router.get("/status")
def get_status(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the state of the caller's closed loop."""
    return get_coordinator(user_id).status()


@router.get("/history")
def get_history(n: ListLimit = 20, user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the last ``n`` adaptation events of the caller's closed loop."""
    return {"events": get_coordinator(user_id).history(n)}
