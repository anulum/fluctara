# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Discovery
"""REST endpoints for unprecedented intelligence modules.

Authorisation (lead first)
--------------------------
Every ``/api/v1/discovery/*`` route sits behind the global authentication
middleware, so ``request.state.user_id`` is always populated. The **dose-response
model** and the **washout tracker** are per-caller resources — each is keyed by
the authenticated token subject in ``_dose_models`` / ``_washout_trackers``, and
the tracker holds health-adjacent post-session effect-decay observations
(EVS/coherence over time and an estimated personal half-life).

The washout surface exposes two route families for the same tracker: the
token-only variants (``/washout/peak`` · ``/washout/baseline`` ·
``/washout/remaining``) and the ``/washout/{user_id}/*`` variants the SvelteKit
frontend calls with the logged-in account's id in the path. In **both** families
the token subject is authoritative — the ``{user_id}`` path segment is a
vestigial contract label that is ignored, so a caller can only ever read or
mutate their **own** tracker, never another account's. The stateless analysis
routes (readiness, reproducibility, polyvagal) hold no per-user state.
"""

from __future__ import annotations

import threading
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v1/discovery", tags=["discovery"])

# ─── Discovery Engine ───────────────────────────────────────────────

_discovery_engine = None


def _lazy_discovery() -> Any:
    global _discovery_engine
    if _discovery_engine is None:
        from fluctara.intelligence.discovery import DiscoveryEngine

        _discovery_engine = DiscoveryEngine()
    return _discovery_engine


@router.get("/insights")
def get_insights(user_id: str = Depends(get_current_user_id)) -> Any:
    eng = _lazy_discovery()
    insights = eng.discover_all(user_id=user_id)
    return {"insights": [asdict(i) for i in insights]}


# ─── Session Context / Readiness ────────────────────────────────────


class ReadinessRequest(BaseModel):
    prior_sleep_quality: float = 0.0
    pre_hrv_rmssd: float = 0.0
    chronotype_alignment: float = 1.0
    estimated_stress: float = 0.5
    days_since_last_session: float = 7.0
    total_session_count: int = 0
    hour_of_day: int = 12


@router.post("/readiness")
def compute_readiness(req: ReadinessRequest) -> Any:
    from fluctara.intelligence.session_context import (
        SessionContext,
        compute_readiness_score,
        readiness_recommendation,
    )

    ctx = SessionContext(
        prior_sleep_quality=req.prior_sleep_quality,
        pre_hrv_rmssd=req.pre_hrv_rmssd,
        chronotype_alignment=req.chronotype_alignment,
        estimated_stress=req.estimated_stress,
        days_since_last_session=req.days_since_last_session,
        total_session_count=req.total_session_count,
        hour_of_day=req.hour_of_day,
    )
    score = compute_readiness_score(ctx)
    return {
        "readiness_score": round(score, 1),
        "recommendation": readiness_recommendation(score),
    }


# ─── Dose-Response ──────────────────────────────────────────────────

_dose_models: dict[str, Any] = {}
_dose_lock = threading.Lock()


def _lazy_dose(user_id: str = Depends(get_current_user_id)) -> Any:
    with _dose_lock:
        if user_id not in _dose_models:
            from fluctara.intelligence.dose_response import DoseResponseModel

            _dose_models[user_id] = DoseResponseModel()
    return _dose_models[user_id]


class DoseRequest(BaseModel):
    evs_score: float = Field(..., ge=0, le=100)
    duration_min: float = Field(..., gt=0)


@router.post("/dose")
def add_dose(req: DoseRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    model = _lazy_dose(user_id)
    state = model.add_session(req.evs_score, req.duration_min)
    return asdict(state)


@router.get("/dose")
def get_dose_state(user_id: str = Depends(get_current_user_id)) -> Any:
    model = _lazy_dose(user_id)
    return asdict(model.current_state())


@router.get("/dose/optimal-timing")
def optimal_timing(user_id: str = Depends(get_current_user_id)) -> Any:
    model = _lazy_dose(user_id)
    return {"optimal_next_session_hours": round(model.optimal_next_session_hours(), 1)}


# ─── Reproducibility ────────────────────────────────────────────────


class ReproducibilityRequest(BaseModel):
    evs_scores: list[float]


@router.post("/reproducibility")
def check_reproducibility(req: ReproducibilityRequest) -> Any:
    from fluctara.intelligence.reproducibility import (
        classify_reproducibility,
        compute_reproducibility,
        should_rotate_protocol,
    )

    r = compute_reproducibility(req.evs_scores)
    return {
        "coefficient": round(r, 4),
        "level": classify_reproducibility(r),
        "should_rotate": should_rotate_protocol(req.evs_scores),
    }


# ─── Polyvagal ──────────────────────────────────────────────────────


class PolyvagalRequest(BaseModel):
    rmssd_ms: float
    hf_power: float
    respiratory_rate: float
    heart_rate_bpm: float = 70.0


@router.post("/polyvagal")
def classify_polyvagal(req: PolyvagalRequest) -> Any:
    from fluctara.protocols.polyvagal import PolyvagalClassifier

    classifier = PolyvagalClassifier()
    result = classifier.classify(
        rmssd_ms=req.rmssd_ms,
        hf_power=req.hf_power,
        respiratory_rate=req.respiratory_rate,
        heart_rate_bpm=req.heart_rate_bpm,
    )
    return asdict(result)


# ─── Washout ────────────────────────────────────────────────────────

_washout_trackers: dict[str, Any] = {}
_washout_lock = threading.Lock()


def _lazy_washout(user_id: str = Depends(get_current_user_id)) -> Any:
    with _washout_lock:
        if user_id not in _washout_trackers:
            from fluctara.intelligence.washout import WashoutTracker

            _washout_trackers[user_id] = WashoutTracker()
    return _washout_trackers[user_id]


class WashoutBaselineRequest(BaseModel):
    measured_effect: float
    hours_since_session: float


@router.post("/washout/{user_id}/peak")
def set_washout_peak_for_user(
    user_id: str,
    peak_evs: float = 70.0,
    caller: str = Depends(get_current_user_id),
) -> Any:
    """Washout peak with explicit user_id in path (SvelteKit frontend pattern).

    The path ``user_id`` is a vestigial contract label — the authenticated token
    subject is authoritative, so the caller only ever touches their own tracker.
    """
    del user_id
    tracker = _lazy_washout(caller)
    tracker.set_peak(peak_evs)
    return {"status": "ok", "peak_evs": peak_evs}


@router.post("/washout/{user_id}/baseline")
def add_washout_baseline_for_user(
    user_id: str,
    req: WashoutBaselineRequest,
    caller: str = Depends(get_current_user_id),
) -> Any:
    """Washout baseline with explicit user_id in path (SvelteKit frontend pattern).

    The path ``user_id`` is a vestigial contract label — the authenticated token
    subject is authoritative, so the caller only ever touches their own tracker.
    """
    del user_id
    tracker = _lazy_washout(caller)
    tracker.record_baseline(req.measured_effect, req.hours_since_session)
    hl = tracker.estimate_half_life()
    return {"half_life_hours": round(hl, 1) if hl else None}


@router.get("/washout/{user_id}/remaining")
def washout_remaining_for_user(
    user_id: str,
    hours_since: float = 0.0,
    caller: str = Depends(get_current_user_id),
) -> Any:
    """Washout remaining with explicit user_id in path (SvelteKit frontend pattern).

    The path ``user_id`` is a vestigial contract label — the authenticated token
    subject is authoritative, so the caller only ever reads their own tracker.
    """
    del user_id
    tracker = _lazy_washout(caller)
    return {"effect_remaining": round(tracker.effect_remaining(hours_since), 2)}


@router.post("/washout/peak")
def set_washout_peak(user_id: str = Depends(get_current_user_id), peak_evs: float = 70.0) -> Any:
    tracker = _lazy_washout(user_id)
    tracker.set_peak(peak_evs)
    return {"status": "ok", "peak_evs": peak_evs}


@router.post("/washout/baseline")
def add_washout_baseline(
    req: WashoutBaselineRequest, user_id: str = Depends(get_current_user_id)
) -> Any:
    tracker = _lazy_washout(user_id)
    tracker.record_baseline(req.measured_effect, req.hours_since_session)
    hl = tracker.estimate_half_life()
    return {"half_life_hours": round(hl, 1) if hl else None}


@router.get("/washout/remaining")
def washout_remaining(user_id: str = Depends(get_current_user_id), hours_since: float = 0.0) -> Any:
    tracker = _lazy_washout(user_id)
    return {"effect_remaining": round(tracker.effect_remaining(hours_since), 2)}
