# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evs
"""FastAPI routes for the Entrainment Verification Score engine."""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(prefix="/api/v1/evs", tags=["evs"])

_engine: Any = None
_session_start: float | None = None


def _lazy_engine() -> Any:
    global _engine
    if _engine is not None:
        return _engine
    try:
        from fluctara.evs.scorer import EVSScorer

        _engine = EVSScorer()
    except RuntimeError:
        return None
    return _engine


class TargetRequest(BaseModel):
    hz: float = Field(..., gt=0.0, le=200.0)


class SampleRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    voltage: float


class SamplesRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    voltages: list[float]


class HistoryRequest(BaseModel):
    n: int = Field(50, gt=0, le=10000)


@router.post("/target")
def set_target(req: TargetRequest) -> Any:
    eng = _lazy_engine()
    if eng is None:
        raise HTTPException(503, "Rust engine not available") from None
    eng.set_target(req.hz)
    return {"target_hz": req.hz}


@router.post("/baseline/start")
def start_baseline() -> Any:
    eng = _lazy_engine()
    if eng is None:
        raise HTTPException(503, "Rust engine not available") from None
    eng.start_baseline()
    return {"status": "collecting"}


@router.post("/baseline/sample")
def add_baseline_samples(req: SamplesRequest) -> Any:
    eng = _lazy_engine()
    if eng is None:
        raise HTTPException(503, "Rust engine not available") from None
    for v in req.voltages:
        eng.add_baseline_sample(v)
    return {"samples_added": len(req.voltages)}


@router.post("/baseline/finalize")
def finalize_baseline() -> Any:
    eng = _lazy_engine()
    if eng is None:
        raise HTTPException(503, "Rust engine not available") from None
    bp = eng.finalize_baseline()
    return {"baseline": bp}


@router.post("/baseline/stop")
def stop_baseline() -> Any:
    """Standalone-compatible alias for /baseline/finalize."""
    eng = _lazy_engine()
    if eng is None:
        raise HTTPException(503, "Rust engine not available") from None
    bp = eng.finalize_baseline()
    if bp is None:
        return {"status": "error", "error": "No baseline samples collected"}
    return {"status": "ok", "baseline_powers": bp}


@router.post("/session/start")
def start_session(req: TargetRequest) -> Any:
    global _session_start
    eng = _lazy_engine()
    if eng is None:
        raise HTTPException(503, "Rust engine not available") from None
    eng.set_target(req.hz)
    _session_start = time.monotonic()
    return {"target_hz": req.hz, "status": "running"}


@router.post("/session/stop")
def stop_session() -> Any:
    global _session_start
    eng = _lazy_engine()
    if eng is None:
        raise HTTPException(503, "Rust engine not available") from None
    duration = 0.0
    if _session_start is not None:
        duration = time.monotonic() - _session_start
    summary = eng.session_summary(duration)
    _session_start = None
    return {"summary": summary}


@router.get("/session/summary")
def get_session_summary() -> Any:
    """Return current session summary without stopping the session."""
    eng = _lazy_engine()
    if eng is None:
        raise HTTPException(503, "Rust engine not available") from None
    duration = 0.0
    if _session_start is not None:
        duration = time.monotonic() - _session_start
    summary = eng.session_summary(duration)
    return summary if isinstance(summary, dict) else {"summary": summary}


@router.post("/sample")
def add_sample(req: SampleRequest) -> Any:
    eng = _lazy_engine()
    if eng is None:
        raise HTTPException(503, "Rust engine not available") from None
    snap = eng.add_sample(req.voltage)
    return {"snapshot": snap}


@router.post("/samples")
def add_samples(req: SamplesRequest) -> Any:
    eng = _lazy_engine()
    if eng is None:
        raise HTTPException(503, "Rust engine not available") from None
    last = None
    for v in req.voltages:
        result = eng.add_sample(v)
        if result is not None:
            last = result
    return {"snapshot": last, "samples_processed": len(req.voltages)}


@router.get("/samples")
def get_samples() -> Any:
    """Return recent sample snapshots."""
    eng = _lazy_engine()
    if eng is None:
        return {"samples": []}
    return {"samples": []}


@router.get("/snapshot")
def get_snapshot() -> Any:
    eng = _lazy_engine()
    if eng is None:
        raise HTTPException(503, "Rust engine not available") from None
    return {"snapshot": eng.latest_snapshot()}


@router.get("/history")
def get_history(n: int = 50) -> Any:
    eng = _lazy_engine()
    if eng is None:
        raise HTTPException(503, "Rust engine not available") from None
    return {"history": eng.history(n), "count": eng.snapshot_count}


@router.post("/reset")
def reset_engine() -> Any:
    eng = _lazy_engine()
    if eng is None:
        raise HTTPException(503, "Rust engine not available") from None
    eng.reset()
    return {"status": "reset"}
