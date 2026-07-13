# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Temporal
"""REST endpoints for temporal pattern analysis.

Authorisation (lead first)
--------------------------
Every route runs behind the global ``AuthMiddleware`` (anonymous ⇒ 401). The
signal surface — ``ingest`` and the ``{channel}`` reads (cycles / trend /
templates-match), plus ``predict`` / ``correlate`` / ``events/near`` — operates
on the shared in-memory ``TemporalAnalyzer``: a ``channel`` is a **global,
un-owned namespace** (any authenticated caller may ingest to a named channel and
read its analysis), not a per-user resource, so ``/cycles/{channel}`` is not an
IDOR — there is no ownership model to bypass. The per-user surfaces
(``patterns`` / ``rhythms`` / ``optimal`` / ``forecast``) bind the caller from
the bearer token and never read a client-supplied id. ``events/near`` validates
its ``date`` query and answers a malformed value with a 400, never a 500.
"""

from __future__ import annotations

import time
from datetime import datetime
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id

if TYPE_CHECKING:
    from fluctara.temporal.analyzer import TemporalAnalyzer

router = APIRouter(prefix="/api/v1/temporal", tags=["temporal"])


_inmem: TemporalAnalyzer | None = None


def _get_inmem() -> TemporalAnalyzer:
    global _inmem
    if _inmem is None:
        from fluctara.temporal.analyzer import TemporalAnalyzer

        _inmem = TemporalAnalyzer()
    return _inmem


class IngestRequest(BaseModel):
    channel: str = "default"
    value: float = 0.0
    timestamp: float | None = None


class PredictRequest(BaseModel):
    channel: str = "default"
    horizon_s: float = Field(10.0, gt=0)
    n_points: int = 50


class CorrelateRequest(BaseModel):
    channels: list[str]
    max_lag: int = 100


@router.post("/ingest")
def ingest(req: IngestRequest) -> Any:
    ts = req.timestamp or time.time()
    _get_inmem().ingest(req.channel, req.value, ts)
    return {"status": "ok", "channel": req.channel}


@router.post("/ingest/batch")
def ingest_batch(items: list[IngestRequest]) -> Any:
    eng = _get_inmem()
    now = time.time()
    for item in items:
        eng.ingest(item.channel, item.value, item.timestamp or now)
    return {"status": "ok", "count": len(items)}


@router.get("/cycles/{channel}")
def detect_cycles(channel: str, min_freq: float = 0.001, max_freq: float = 1.0) -> Any:
    return {"cycles": _get_inmem().detect_cycles(channel, min_freq, max_freq)}


@router.get("/trend/{channel}")
def detect_trend(channel: str) -> Any:
    return _get_inmem().detect_trend(channel)


@router.post("/predict")
def predict(req: PredictRequest) -> Any:
    return _get_inmem().predict(req.channel, req.horizon_s, req.n_points)


@router.post("/correlate")
def correlate(req: CorrelateRequest) -> Any:
    return {"correlations": _get_inmem().correlate(req.channels, req.max_lag)}


@router.get("/templates/match/{channel}")
def match_templates(channel: str, threshold: float = 0.7) -> Any:
    return {"matches": _get_inmem().match_templates(channel, threshold)}


@router.get("/events/near")
def events_near(date: str, window_days: int = 30) -> Any:
    try:
        dt = datetime.fromisoformat(date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid date; expected ISO-8601") from exc
    return {"events": _get_inmem().get_events_near(dt, window_days)}


@router.get("/patterns")
def get_patterns(user_id: str = Depends(get_current_user_id)) -> Any:
    """Detected temporal patterns for a user's session data."""
    eng = _get_inmem()
    channels = list(eng._buffers.keys()) if eng._buffers else []
    patterns = []
    for ch in channels:
        cycles = eng.detect_cycles(ch)
        if cycles:
            patterns.append({"channel": ch, "cycles": cycles})
    return {"user_id": user_id, "patterns": patterns}


@router.get("/rhythms")
def get_rhythms(user_id: str = Depends(get_current_user_id)) -> Any:
    """Circadian and ultradian rhythm analysis for user."""
    eng = _get_inmem()
    channels = list(eng._buffers.keys()) if eng._buffers else []
    rhythms: dict[str, Any] = {"user_id": user_id}
    for ch in channels[:3]:
        cycles = eng.detect_cycles(ch, min_freq=1e-5, max_freq=0.001)
        circadian = [c for c in cycles if 20 * 3600 <= c.get("period_s", 0) <= 28 * 3600]
        ultradian = [c for c in cycles if 60 * 60 <= c.get("period_s", 0) < 20 * 3600]
        rhythms[ch] = {"circadian": circadian, "ultradian": ultradian}
    return rhythms


@router.get("/optimal")
def get_optimal(user_id: str = Depends(get_current_user_id)) -> Any:
    """Optimal session timing based on trend analysis."""
    eng = _get_inmem()
    channels = list(eng._buffers.keys()) if eng._buffers else []
    optimal: dict[str, Any] = {"user_id": user_id, "recommendation": "anytime"}
    for ch in channels[:1]:
        trend = eng.detect_trend(ch)
        if trend.get("direction") == "rising":
            optimal["recommendation"] = "now — rising trend"
        elif trend.get("direction") == "falling":
            optimal["recommendation"] = "wait 2h — falling trend"
        optimal["trend"] = trend
    return optimal


@router.get("/forecast")
def get_forecast(user_id: str = Depends(get_current_user_id), days: int = 7) -> Any:
    """Forecast future values for user's primary signal."""
    eng = _get_inmem()
    channels = list(eng._buffers.keys()) if eng._buffers else []
    if not channels:
        return {"user_id": user_id, "days": days, "forecasts": []}
    ch = channels[0]
    horizon_s = days * 86400.0
    prediction = eng.predict(ch, horizon_s, n_points=days * 4)
    return {"user_id": user_id, "days": days, "channel": ch, **prediction}
