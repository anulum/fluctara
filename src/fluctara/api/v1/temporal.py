# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for temporal pattern analysis."""

from __future__ import annotations

import time
from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel, Field

from fluctara.temporal.engine import TemporalEngine

router = APIRouter(prefix="/api/v1/temporal", tags=["temporal"])

_engine: TemporalEngine | None = None


def _lazy() -> TemporalEngine:
    global _engine
    if _engine is None:
        _engine = TemporalEngine()
    return _engine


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
def ingest(req: IngestRequest):
    ts = req.timestamp or time.time()
    _lazy().ingest(req.channel, req.value, ts)
    return {"status": "ok", "channel": req.channel}


@router.post("/ingest/batch")
def ingest_batch(items: list[IngestRequest]):
    eng = _lazy()
    now = time.time()
    for item in items:
        eng.ingest(item.channel, item.value, item.timestamp or now)
    return {"status": "ok", "count": len(items)}


@router.get("/cycles/{channel}")
def detect_cycles(channel: str, min_freq: float = 0.001, max_freq: float = 1.0):
    return {"cycles": _lazy().detect_cycles(channel, min_freq, max_freq)}


@router.get("/trend/{channel}")
def detect_trend(channel: str):
    return _lazy().detect_trend(channel)


@router.post("/predict")
def predict(req: PredictRequest):
    return _lazy().predict(req.channel, req.horizon_s, req.n_points)


@router.post("/correlate")
def correlate(req: CorrelateRequest):
    return {"correlations": _lazy().correlate(req.channels, req.max_lag)}


@router.get("/templates/match/{channel}")
def match_templates(channel: str, threshold: float = 0.7):
    return {"matches": _lazy().match_templates(channel, threshold)}


@router.get("/events/near")
def events_near(date: str, window_days: int = 30):
    dt = datetime.fromisoformat(date)
    return {"events": _lazy().get_events_near(dt, window_days)}
