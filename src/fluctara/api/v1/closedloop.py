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

from fluctara.api.v1.closedloop_ocular import router as ocular_router
from fluctara.api.v1.deps import ListLimit, get_current_user_id
from fluctara.api.v1.loop_plan import remember_paid_loop
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.closedloop.provider import get_coordinator
from fluctara.safety.flight_recorder import flight_bundle_count, remember_flight_bundle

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
    remember_paid_loop(coord)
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


@router.post("/safety-flight")
def remember_safety_flight(
    bundle: dict[str, Any], user_id: str = Depends(get_current_user_id)
) -> Any:
    """Verify the worklet's flight ring and keep that sealed export for the caller.

    The export is biometric data under ``RET-BIOMETRIC`` (a withdrawal deletes it through
    ``forget_safety_flight_records``), so it is received only while ``PUR-BIOMETRIC`` allows
    collection. Without the choice, or after it is withdrawn, the shared 403
    ``privacy_choice_required`` answer refuses it and nothing is stored, so a ring a client
    uploads when its session tears down after a withdrawal is not kept.
    """
    require_biometric_choice(user_id)
    try:
        remember_flight_bundle(user_id, bundle)
    except TypeError:
        # A null timestamp or scale is a bad record, not an unhandled crash.
        raise HTTPException(status_code=400, detail="flight record was refused") from None
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=422, detail="flight record was refused") from exc
    return {"stored": flight_bundle_count(user_id)}


@router.get("/safety-flight")
def read_safety_flight(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return how many sealed flight exports the caller has.

    The live ring stays on the worklet.
    """
    return {"stored": flight_bundle_count(user_id)}


router.include_router(ocular_router)
