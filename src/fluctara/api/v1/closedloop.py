# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for closed-loop coordinator."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from fluctara.closedloop.coordinator import ClosedLoopCoordinator

router = APIRouter(prefix="/api/v1/closedloop", tags=["closedloop"])

_coordinator: ClosedLoopCoordinator | None = None


def _lazy_coordinator() -> ClosedLoopCoordinator:
    global _coordinator
    if _coordinator is None:
        _coordinator = ClosedLoopCoordinator()
    return _coordinator


@router.post("/start")
def start_closedloop() -> Any:
    coord = _lazy_coordinator()
    try:
        from fluctara.biometrics.engine import ClosedLoopEngine

        loop = ClosedLoopEngine()
        coord.configure(loop_engine=loop)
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
