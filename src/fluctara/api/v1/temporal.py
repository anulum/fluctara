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

Persistence (write-behind, bounded loss)
----------------------------------------
The module-global analyzer stays the hot working set (ingest is an O(1) deque
append), and a request-scoped :class:`TemporalSegmentStore` behind
``Depends(get_db)`` persists one ``segment`` row per ``FLUSH_EVERY`` samples
per channel; reads hydrate a channel's buffer from the newest stored segments
on first access after a process start (see :mod:`fluctara.temporal.segments`).
A crash loses at most the samples since the last flush boundary — this surface
is bounded-loss, not fully durable, and with several worker processes each
holds its own working set (a pre-existing property of the in-memory analyzer).
"""

from __future__ import annotations

import time
from datetime import datetime
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, field_validator

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.privacy.biometric_routes import is_biometric_name

if TYPE_CHECKING:
    from fluctara.temporal.analyzer import TemporalAnalyzer
    from fluctara.temporal.segments import PersistedTemporalStream, TemporalSegmentStore

router = APIRouter(prefix="/api/v1/temporal", tags=["temporal"])

#: The most points ``/predict`` returns, and its longest horizon (30 days, in seconds).
MAX_PREDICTION_POINTS = 1000
MAX_HORIZON_S = 30 * 86_400.0
#: The longest ``/forecast``; it returns four points a day.
MAX_FORECAST_DAYS = 30
#: A channel keeps its newest 10000 samples, so no lag beyond half of them is searched.
MAX_CORRELATION_LAG = 5000
#: ``/correlate`` pairs every two channels and hydrates each, so their number is bounded.
MAX_CORRELATED_CHANNELS = 16


_inmem: TemporalAnalyzer | None = None
_stream: PersistedTemporalStream | None = None


def _get_inmem() -> TemporalAnalyzer:
    """The process's analyzer, made on first use."""
    global _inmem
    if _inmem is None:
        from fluctara.temporal.analyzer import TemporalAnalyzer

        _inmem = TemporalAnalyzer()
    return _inmem


def _get_stream() -> PersistedTemporalStream:
    """The write-behind stream over the analyzer, made on first use."""
    global _stream
    if _stream is None:
        from fluctara.temporal.segments import PersistedTemporalStream

        _stream = PersistedTemporalStream(_get_inmem())
    return _stream


def _store(db: Session = Depends(get_db)) -> TemporalSegmentStore:
    """Request-scoped segment store (persistence stack deferred to first call)."""
    from fluctara.temporal.segments import TemporalSegmentStore

    return TemporalSegmentStore(db=db)


class IngestRequest(BaseModel):
    """One value for a channel of the shared temporal namespace."""

    model_config = ConfigDict(allow_inf_nan=False)
    channel: str = "default"
    value: float = 0.0
    timestamp: float | None = None

    @field_validator("channel")
    @classmethod
    def _not_a_body_reading(cls, channel: str) -> str:
        """Refuse a channel named like a body reading: every account can read this namespace."""
        if is_biometric_name(channel):
            raise ValueError(
                "body readings cannot be ingested: every signed-in account can read a channel"
            )
        return channel


class PredictRequest(BaseModel):
    """A prediction of one channel: 1–1000 points over a horizon of at most 30 days.

    Until 2026-11-24 neither was bounded: ``n_points`` sized the arrays and the answer, so
    one request could ask for billions of points, and ``-1`` was a 500. A JSON boolean is
    refused for either, not read as 1 (since 2026-11-24).
    """

    model_config = ConfigDict(allow_inf_nan=False)
    channel: str = "default"
    horizon_s: StrictFloat | StrictInt = Field(10.0, gt=0, le=MAX_HORIZON_S)
    n_points: StrictInt = Field(50, ge=1, le=MAX_PREDICTION_POINTS)


class CorrelateRequest(BaseModel):
    """At most 16 channels to correlate pairwise, searching lags of 0–5000 samples.

    ``max_lag`` is an integer; a JSON boolean is refused, not read as 1.
    """

    channels: list[str] = Field(max_length=MAX_CORRELATED_CHANNELS)
    max_lag: StrictInt = Field(100, ge=0, le=MAX_CORRELATION_LAG)


@router.post("/ingest")
def ingest(req: IngestRequest, store: TemporalSegmentStore = Depends(_store)) -> Any:
    """Append one value to a channel of the shared namespace."""
    ts = req.timestamp or time.time()
    _get_stream().ingest(req.channel, req.value, ts, store)
    return {"status": "ok", "channel": req.channel}


@router.post("/ingest/batch")
def ingest_batch(items: list[IngestRequest], store: TemporalSegmentStore = Depends(_store)) -> Any:
    """Append several values, each to its channel; the count is returned."""
    stream = _get_stream()
    now = time.time()
    for item in items:
        stream.ingest(item.channel, item.value, item.timestamp or now, store)
    return {"status": "ok", "count": len(items)}


@router.get("/cycles/{channel}")
def detect_cycles(
    channel: str,
    min_freq: float = Query(0.001, ge=0, allow_inf_nan=False),
    max_freq: float = Query(1.0, gt=0, allow_inf_nan=False),
    store: TemporalSegmentStore = Depends(_store),
) -> Any:
    """Cycles of a channel between finite, non-negative frequency bounds (Hz)."""
    _get_stream().ensure_hydrated(channel, store)
    return {"cycles": _get_inmem().detect_cycles(channel, min_freq, max_freq)}


@router.get("/trend/{channel}")
def detect_trend(channel: str, store: TemporalSegmentStore = Depends(_store)) -> Any:
    """The trend of a channel."""
    _get_stream().ensure_hydrated(channel, store)
    return _get_inmem().detect_trend(channel)


@router.post("/predict")
def predict(req: PredictRequest, store: TemporalSegmentStore = Depends(_store)) -> Any:
    """Predict a channel: ``n_points`` (1–1000) over ``horizon_s`` (at most 30 days)."""
    _get_stream().ensure_hydrated(req.channel, store)
    return _get_inmem().predict(req.channel, req.horizon_s, req.n_points)


@router.post("/correlate")
def correlate(req: CorrelateRequest, store: TemporalSegmentStore = Depends(_store)) -> Any:
    """Cross-correlate every two of at most 16 channels, with lags up to ``max_lag``."""
    stream = _get_stream()
    for channel in req.channels:
        stream.ensure_hydrated(channel, store)
    return {"correlations": _get_inmem().correlate(req.channels, req.max_lag)}


@router.get("/templates/match/{channel}")
def match_templates(
    channel: str,
    threshold: float = Query(0.7, ge=0, le=1, allow_inf_nan=False),
    store: TemporalSegmentStore = Depends(_store),
) -> Any:
    """Canonical waveforms that match a channel at ``threshold`` (finite, 0–1) or above."""
    _get_stream().ensure_hydrated(channel, store)
    return {"matches": _get_inmem().match_templates(channel, threshold)}


@router.get("/events/near")
def events_near(date: str, window_days: int = 30) -> Any:
    """Historical events within ``window_days`` of an ISO-8601 date, or on its anniversary."""
    try:
        dt = datetime.fromisoformat(date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid date; expected ISO-8601") from exc
    return {"events": _get_inmem().get_events_near(dt, window_days)}


@router.get("/patterns")
def get_patterns(
    user_id: str = Depends(get_current_user_id),
    store: TemporalSegmentStore = Depends(_store),
) -> Any:
    """Detected temporal patterns for a user's session data."""
    _get_stream().ensure_all_hydrated(store)
    eng = _get_inmem()
    patterns = []
    for ch in eng.channels():
        cycles = eng.detect_cycles(ch)
        if cycles:
            patterns.append({"channel": ch, "cycles": cycles})
    return {"user_id": user_id, "patterns": patterns}


@router.get("/rhythms")
def get_rhythms(
    user_id: str = Depends(get_current_user_id),
    store: TemporalSegmentStore = Depends(_store),
) -> Any:
    """Circadian and ultradian rhythm analysis for user."""
    _get_stream().ensure_all_hydrated(store)
    eng = _get_inmem()
    rhythms: dict[str, Any] = {"user_id": user_id}
    for ch in eng.channels()[:3]:
        cycles = eng.detect_cycles(ch, min_freq=1e-5, max_freq=0.001)
        circadian = [c for c in cycles if 20 * 3600 <= c.get("period_s", 0) <= 28 * 3600]
        ultradian = [c for c in cycles if 60 * 60 <= c.get("period_s", 0) < 20 * 3600]
        rhythms[ch] = {"circadian": circadian, "ultradian": ultradian}
    return rhythms


@router.get("/optimal")
def get_optimal(
    user_id: str = Depends(get_current_user_id),
    store: TemporalSegmentStore = Depends(_store),
) -> Any:
    """Optimal session timing based on trend analysis."""
    _get_stream().ensure_all_hydrated(store)
    eng = _get_inmem()
    optimal: dict[str, Any] = {"user_id": user_id, "recommendation": "anytime"}
    for ch in eng.channels()[:1]:
        trend = eng.detect_trend(ch)
        if trend.get("direction") == "rising":
            optimal["recommendation"] = "now — rising trend"
        elif trend.get("direction") == "falling":
            optimal["recommendation"] = "wait 2h — falling trend"
        optimal["trend"] = trend
    return optimal


@router.get("/forecast")
def get_forecast(
    user_id: str = Depends(get_current_user_id),
    days: int = Query(7, ge=1, le=MAX_FORECAST_DAYS),
    store: TemporalSegmentStore = Depends(_store),
) -> Any:
    """Forecast the first channel of the shared namespace over ``days`` (1–30), four points a day.

    Until 2026-11-24 ``days`` was not bounded: it set the number of points, so one request
    could ask for billions of them, and ``-1`` was a 500.
    """
    _get_stream().ensure_all_hydrated(store)
    eng = _get_inmem()
    channels = eng.channels()
    if not channels:
        return {"user_id": user_id, "days": days, "forecasts": []}
    ch = channels[0]
    horizon_s = days * 86400.0
    prediction = eng.predict(ch, horizon_s, n_points=days * 4)
    return {"user_id": user_id, "days": days, "channel": ch, **prediction}
