# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closedloop
"""REST endpoints for closed-loop coordinator."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.provider import get_coordinator

router = APIRouter(prefix="/api/v1/closedloop", tags=["closedloop"])


def _lazy_coordinator() -> ClosedLoopCoordinator:
    # Shared across REST / WS / orchestrator via the provider, so /closedloop/
    # status reflects adaptations made over the WebSocket or by the orchestrator.
    return get_coordinator()


@router.post("/start")
def start_closedloop() -> Any:
    coord = _lazy_coordinator()
    try:
        from fluctara.biometrics.processing import BiometricsAnalyzer, ClosedLoopController

        # Configure both engines so ingested HRV/EEG actually drive the rules.
        coord.configure(loop_engine=ClosedLoopController(), bio=BiometricsAnalyzer())
    except RuntimeError:
        raise HTTPException(503, "Rust engine not available") from None
    coord.start()
    return {"status": "started"}


@router.post("/stop")
def stop_closedloop() -> Any:
    coord = _lazy_coordinator()
    coord.stop()
    return {"status": "stopped"}


@router.get("/status")
def get_status() -> Any:
    return _lazy_coordinator().status()


@router.get("/history")
def get_history(n: int = 20) -> Any:
    return {"events": _lazy_coordinator().history(n)}
