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
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from fluctara.db.deps import Session, get_db

if TYPE_CHECKING:
    from fluctara.temporal.engine import TemporalEngine
    from fluctara.temporal.orm_engine import ORMTemporalEngine

router = APIRouter(prefix="/api/v1/temporal", tags=["temporal"])


_inmem: TemporalEngine | None = None


def _get_inmem() -> TemporalEngine:
    global _inmem
    if _inmem is None:
        from fluctara.temporal.engine import TemporalEngine

        _inmem = TemporalEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMTemporalEngine:
    from fluctara.temporal.orm_engine import ORMTemporalEngine

    return ORMTemporalEngine(db=db)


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
    dt = datetime.fromisoformat(date)
    return {"events": _get_inmem().get_events_near(dt, window_days)}
