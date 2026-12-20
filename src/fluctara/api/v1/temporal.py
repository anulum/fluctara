# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Temporal
"""REST endpoints for temporal pattern analysis.

Authorisation and account isolation (lead first)
------------------------------------------------
Every route runs behind the global ``AuthMiddleware`` (anonymous ⇒ 401) and
binds the caller from the bearer token; no route reads a client-supplied
account id. Every account has its own channels: ``ingest`` writes, and the
``{channel}`` reads (cycles / trend / templates-match), ``predict``,
``correlate`` and the all-channel views (``patterns`` / ``rhythms`` /
``optimal`` / ``forecast``) read, only the caller's own analyser and its own
owned rows, so two accounts using the same channel name see nothing of each
other. A name the caller never used reads as an empty channel and creates no
state. ``events/near`` reads only the built-in historical catalogue; it
validates its ``date`` query and answers a malformed value with a 400.

Until 2026-12-01 a channel was one global namespace that every account could
write and read. Rows persisted then carry no owner and are never read (see
:data:`fluctara.temporal.segments.LEGACY_KINDS`).

Bounds
------
An account keeps at most :data:`~fluctara.temporal.segments.MAX_CHANNELS_PER_ACCOUNT`
channels (a new one beyond is a 409, before any state is made), a batch holds at
most :data:`MAX_INGEST_BATCH` values, a channel name at most
:data:`MAX_CHANNEL_LENGTH` characters, and ``events/near`` looks at most
:data:`MAX_EVENT_WINDOW_DAYS` days away.

Persistence (write-behind, bounded loss)
----------------------------------------
The account's analyser is the hot working set (ingest is an O(1) deque
append), and a request-scoped :class:`TemporalSegmentStore` of the caller
behind ``Depends(get_db)`` persists one owned segment row per ``FLUSH_EVERY``
samples per channel; reads hydrate a channel's buffer from the newest stored
segments on first access after a process start (see
:mod:`fluctara.temporal.segments`). A crash loses at most the samples since the
last flush boundary — this surface is bounded-loss, not fully durable, and with
several worker processes each holds its own working set (a pre-existing
property of the in-memory analyser).

Erasure
-------
Account erasure removes the persisted rows through the GenericStore rights
component (they are owned), and :func:`erase_user_data`, registered in
:data:`fluctara.privacy.compat_memory_erasure.COMPAT_MEMORY_ERASERS`, drops the
account's working set, including samples not yet flushed.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, field_validator

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.privacy.biometric_routes import is_biometric_name

if TYPE_CHECKING:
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
#: The most values one ``/ingest/batch`` takes (since 2026-12-01; it was unbounded).
MAX_INGEST_BATCH = 1000
#: The longest channel name (since 2026-12-01).
MAX_CHANNEL_LENGTH = 128
#: The widest ``/events/near`` window, in days (since 2026-12-01; it was unbounded).
MAX_EVENT_WINDOW_DAYS = 366

ChannelName = Annotated[str, Field(max_length=MAX_CHANNEL_LENGTH)]

_streams: dict[str, PersistedTemporalStream] = {}
_streams_lock = threading.Lock()
#: Accounts erased in this process. Their requests are refused with 410 from the erasure
#: hook on, which comes before the account's credentials and owned rows are deleted.
_erased: set[str] = set()


def _get_stream(user_id: str) -> PersistedTemporalStream:
    """Return the account's write-behind stream over its own analyser, made on first use.

    Parameters
    ----------
    user_id : str
        Account identifier used to scope the operation.

    Returns
    -------
    PersistedTemporalStream
        Account stream backed by the persistent channel store.

    Raises
    ------
    HTTPException
        410 when the account was erased in this process.
    """
    with _streams_lock:
        if user_id in _erased:
            raise HTTPException(status_code=410, detail="the account's data has been erased")
        stream = _streams.get(user_id)
        if stream is None:
            from fluctara.temporal.analyzer import TemporalAnalyzer
            from fluctara.temporal.segments import PersistedTemporalStream

            stream = PersistedTemporalStream(TemporalAnalyzer())
            _streams[user_id] = stream
        return stream


def erase_user_data(user_id: str) -> int:
    """Fence the account, drop its working set and wait for its writes; return its channels.

    The rights job runs this hook before it deletes the account's credentials and, later,
    its owned rows. From here on the account's requests are refused, the retired stream
    takes no sample and starts no flush, and this call returns only after every flush
    already writing has committed. The owned rows the GenericStore component then purges
    are therefore the last. The fence covers this process; the service runs one worker.
    """
    with _streams_lock:
        _erased.add(user_id)
        stream = _streams.pop(user_id, None)
    if stream is None:
        return 0
    stream.retire()
    return len(stream.analyzer.channels())


def _store(
    user_id: str = Depends(get_current_user_id), db: Session = Depends(get_db)
) -> TemporalSegmentStore:
    """Request-scoped segment store of the caller (persistence stack deferred to first call)."""
    from fluctara.temporal.segments import TemporalSegmentStore

    return TemporalSegmentStore(user_id, db=db)


def _channel_limit(exc: Exception) -> HTTPException:
    """Build the HTTP 409 response for a new channel beyond the account's bound."""
    return HTTPException(status_code=409, detail=str(exc))


class IngestRequest(BaseModel):
    """One value for one of the caller's channels."""

    model_config = ConfigDict(allow_inf_nan=False)
    channel: ChannelName = "default"
    value: float = 0.0
    timestamp: float | None = None

    @field_validator("channel")
    @classmethod
    def _not_a_body_reading(cls, channel: str) -> str:
        """Refuse a channel named like a body reading: this surface takes no biometric choice."""
        if is_biometric_name(channel):
            raise ValueError(
                "body readings cannot be ingested: temporal channels are not covered by "
                "the biometric choice"
            )
        return channel


class PredictRequest(BaseModel):
    """A prediction of one channel: 1–1000 points over a horizon of at most 30 days.

    Until 2026-11-24 neither was bounded: ``n_points`` sized the arrays and the answer, so
    one request could ask for billions of points, and ``-1`` was a 500. A JSON boolean is
    refused for either, not read as 1 (since 2026-11-24).
    """

    model_config = ConfigDict(allow_inf_nan=False)
    channel: ChannelName = "default"
    horizon_s: StrictFloat | StrictInt = Field(10.0, gt=0, le=MAX_HORIZON_S)
    n_points: StrictInt = Field(50, ge=1, le=MAX_PREDICTION_POINTS)


class CorrelateRequest(BaseModel):
    """At most 16 channels to correlate pairwise, searching lags of 0–5000 samples.

    ``max_lag`` is an integer; a JSON boolean is refused, not read as 1.
    """

    channels: list[ChannelName] = Field(max_length=MAX_CORRELATED_CHANNELS)
    max_lag: StrictInt = Field(100, ge=0, le=MAX_CORRELATION_LAG)


@router.post("/ingest")
def ingest(
    req: IngestRequest,
    user_id: str = Depends(get_current_user_id),
    store: TemporalSegmentStore = Depends(_store),
) -> Any:
    """Append one value to one of the caller's channels."""
    from fluctara.temporal.segments import TemporalChannelLimitError, TemporalStreamRetiredError

    ts = req.timestamp or time.time()
    try:
        _get_stream(user_id).ingest(req.channel, req.value, ts, store)
    except TemporalChannelLimitError as exc:
        raise _channel_limit(exc) from exc
    except TemporalStreamRetiredError as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    return {"status": "ok", "channel": req.channel}


@router.post("/ingest/batch")
def ingest_batch(
    items: Annotated[list[IngestRequest], Body(max_length=MAX_INGEST_BATCH)],
    user_id: str = Depends(get_current_user_id),
    store: TemporalSegmentStore = Depends(_store),
) -> Any:
    """Append at most 1000 values, each to the caller's channel; the count is returned.

    The batch's channels are admitted as one step before any value is taken: a batch whose
    new channels would exceed the account's bound is refused whole with a 409, and a
    concurrent request cannot take the room this batch was admitted with.
    """
    from fluctara.temporal.segments import TemporalChannelLimitError, TemporalStreamRetiredError

    stream = _get_stream(user_id)
    now = time.time()
    try:
        stream.reserve({item.channel for item in items}, store)
        for item in items:
            stream.ingest(item.channel, item.value, item.timestamp or now, store)
    except TemporalChannelLimitError as exc:
        raise _channel_limit(exc) from exc
    except TemporalStreamRetiredError as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    return {"status": "ok", "count": len(items)}


@router.get("/cycles/{channel}")
def detect_cycles(
    channel: Annotated[str, Path(max_length=MAX_CHANNEL_LENGTH)],
    min_freq: float = Query(0.001, ge=0, allow_inf_nan=False),
    max_freq: float = Query(1.0, gt=0, allow_inf_nan=False),
    user_id: str = Depends(get_current_user_id),
    store: TemporalSegmentStore = Depends(_store),
) -> Any:
    """Cycles of one of the caller's channels between finite, non-negative bounds (Hz)."""
    stream = _get_stream(user_id)
    stream.ensure_hydrated(channel, store)
    return {"cycles": stream.analyzer.detect_cycles(channel, min_freq, max_freq)}


@router.get("/trend/{channel}")
def detect_trend(
    channel: Annotated[str, Path(max_length=MAX_CHANNEL_LENGTH)],
    user_id: str = Depends(get_current_user_id),
    store: TemporalSegmentStore = Depends(_store),
) -> Any:
    """Return the trend of one of the caller's channels."""
    stream = _get_stream(user_id)
    stream.ensure_hydrated(channel, store)
    return stream.analyzer.detect_trend(channel)


@router.post("/predict")
def predict(
    req: PredictRequest,
    user_id: str = Depends(get_current_user_id),
    store: TemporalSegmentStore = Depends(_store),
) -> Any:
    """Predict a caller's channel: ``n_points`` (1–1000) over ``horizon_s`` (≤ 30 days)."""
    stream = _get_stream(user_id)
    stream.ensure_hydrated(req.channel, store)
    return stream.analyzer.predict(req.channel, req.horizon_s, req.n_points)


@router.post("/correlate")
def correlate(
    req: CorrelateRequest,
    user_id: str = Depends(get_current_user_id),
    store: TemporalSegmentStore = Depends(_store),
) -> Any:
    """Cross-correlate every two of at most 16 of the caller's channels, lags up to ``max_lag``."""
    stream = _get_stream(user_id)
    for channel in req.channels:
        stream.ensure_hydrated(channel, store)
    return {"correlations": stream.analyzer.correlate(req.channels, req.max_lag)}


@router.get("/templates/match/{channel}")
def match_templates(
    channel: Annotated[str, Path(max_length=MAX_CHANNEL_LENGTH)],
    threshold: float = Query(0.7, ge=0, le=1, allow_inf_nan=False),
    user_id: str = Depends(get_current_user_id),
    store: TemporalSegmentStore = Depends(_store),
) -> Any:
    """Canonical waveforms that match a caller's channel at ``threshold`` (finite, 0–1) or above."""
    stream = _get_stream(user_id)
    stream.ensure_hydrated(channel, store)
    return {"matches": stream.analyzer.match_templates(channel, threshold)}


@router.get("/events/near")
def events_near(
    date: Annotated[str, Query(max_length=64)],
    window_days: int = Query(30, ge=0, le=MAX_EVENT_WINDOW_DAYS),
) -> Any:
    """Catalogue events within ``window_days`` (0–366) of an ISO-8601 date, or its anniversary."""
    from fluctara.temporal.analyzer import TemporalAnalyzer

    try:
        dt = datetime.fromisoformat(date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid date; expected ISO-8601") from exc
    return {"events": TemporalAnalyzer().get_events_near(dt, window_days)}


@router.get("/patterns")
def get_patterns(
    user_id: str = Depends(get_current_user_id),
    store: TemporalSegmentStore = Depends(_store),
) -> Any:
    """Return detected temporal patterns in the caller's channels."""
    stream = _get_stream(user_id)
    stream.ensure_all_hydrated(store)
    eng = stream.analyzer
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
    """Circadian and ultradian rhythm analysis of the caller's first three channels."""
    stream = _get_stream(user_id)
    stream.ensure_all_hydrated(store)
    eng = stream.analyzer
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
    """Optimal session timing from the trend of the caller's first channel."""
    stream = _get_stream(user_id)
    stream.ensure_all_hydrated(store)
    eng = stream.analyzer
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
    """Forecast the caller's first channel over ``days`` (1–30), four points a day.

    Until 2026-11-24 ``days`` was not bounded: it set the number of points, so one request
    could ask for billions of them, and ``-1`` was a 500.
    """
    stream = _get_stream(user_id)
    stream.ensure_all_hydrated(store)
    eng = stream.analyzer
    channels = eng.channels()
    if not channels:
        return {"user_id": user_id, "days": days, "forecasts": []}
    ch = channels[0]
    horizon_s = days * 86400.0
    prediction = eng.predict(ch, horizon_s, n_points=days * 4)
    return {"user_id": user_id, "days": days, "channel": ch, **prediction}
