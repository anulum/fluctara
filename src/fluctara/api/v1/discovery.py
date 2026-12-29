# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Discovery
"""REST endpoints for the discovery intelligence modules.

Authorisation (lead first)
--------------------------
Every ``/api/v1/discovery/*`` route sits behind the global authentication
middleware, so ``request.state.user_id`` is always populated. The **dose-response
model** and the **washout tracker** are per-caller resources keyed by the
authenticated token subject, and both are durable — persisted per owner in the
``"intelligence_dose"`` (``DoseStore``) and ``"intelligence_washout"``
(``WashoutStore``) engines respectively. They hold health-adjacent state
(cumulative entrainment exposure and its current prior-model response projection;
post-session effect-decay observations with an estimated personal half-life) that
now survives a restart.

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

from dataclasses import asdict
from datetime import date
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.db.deps import Session, get_db
from fluctara.first_use import made_once
from fluctara.privacy.score_retention import score_write

if TYPE_CHECKING:
    from fluctara.intelligence.dose_persistence import DoseStore
    from fluctara.intelligence.washout_persistence import WashoutStore

router = APIRouter(prefix="/api/v1/discovery", tags=["discovery"])

# ─── Discovery Engine ───────────────────────────────────────────────

# Durations must fit a calendar interval, including when supplied in hours
# or minutes. This bounds squaring and exposure calculations on finite input.
_MAX_DAYS = date.max.toordinal()
_Hours = Annotated[float, Query(ge=0, le=_MAX_DAYS * 24, allow_inf_nan=False)]
_Score = Annotated[float, Field(ge=0, le=100)]

_discovery_engine = None


@made_once
def _lazy_discovery() -> Any:
    """Reuse the process-local miner and defer its import until the first request."""
    global _discovery_engine
    if _discovery_engine is None:
        from fluctara.intelligence.discovery import InsightMiner

        _discovery_engine = InsightMiner()
    return _discovery_engine


@router.get("/insights")
def get_insights(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return patterns for the authenticated account or an insufficient-data record."""
    eng = _lazy_discovery()
    insights = eng.discover_all(user_id=user_id)
    return {"insights": [asdict(i) for i in insights]}


# ─── Session Context / Readiness ────────────────────────────────────


class ReadinessRequest(BaseModel):
    """Describe pre-session context. Any explicit RMSSD value requires biometric consent."""

    model_config = ConfigDict(allow_inf_nan=False)
    prior_sleep_quality: float = Field(0.0, ge=0, le=100)
    pre_hrv_rmssd: float = Field(0.0, ge=0)
    chronotype_alignment: float = Field(1.0, ge=0, le=1)
    estimated_stress: float = Field(0.5, ge=0, le=1)
    days_since_last_session: float = Field(7.0, ge=0, le=_MAX_DAYS)
    total_session_count: int = Field(0, ge=0)
    hour_of_day: int = Field(12, ge=0, le=23)


@router.post("/readiness")
def compute_readiness(req: ReadinessRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Score session readiness; a supplied pre-session RMSSD needs the biometric choice."""
    if "pre_hrv_rmssd" in req.model_fields_set:
        require_biometric_choice(user_id)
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


def _dose_store(db: Session = Depends(get_db)) -> DoseStore:
    """Load the dose-response store lazily for this request.

    Defer the database import until the first request that needs this store.
    """
    from fluctara.intelligence.dose_persistence import DoseStore

    return DoseStore(db)


class DoseRequest(BaseModel):
    """Pair a session EVS score on the 0–100 scale with its positive duration in minutes."""

    model_config = ConfigDict(allow_inf_nan=False)
    evs_score: _Score
    duration_min: float = Field(gt=0, le=_MAX_DAYS * 1440)


@router.post("/dose")
def add_dose(
    req: DoseRequest,
    user_id: str = Depends(get_current_user_id),
    store: DoseStore = Depends(_dose_store),
) -> Any:
    """Append one exposure for the caller and return the updated prior-based projection."""
    with score_write(user_id, True):
        state = store.add_session(user_id, req.evs_score, req.duration_min)
    return asdict(state)


@router.get("/dose")
def get_dose_state(
    user_id: str = Depends(get_current_user_id),
    store: DoseStore = Depends(_dose_store),
) -> Any:
    """Read the current projection without adding an observation."""
    return asdict(store.current_state(user_id))


@router.get("/dose/prior-timing")
def population_prior_timing(
    user_id: str = Depends(get_current_user_id),
    store: DoseStore = Depends(_dose_store),
) -> Any:
    """Return the unfitted decay interval as a scheduling hypothesis, never an optimum."""
    interval = store.population_prior_next_session_interval_hours(user_id)
    half_life_prior = store.current_state(user_id).decay_half_life_prior
    return {
        "population_prior_next_session_interval_hours": (
            round(interval, 1) if interval is not None else None
        ),
        "decay_half_life_prior": asdict(half_life_prior),
        "basis": half_life_prior.basis.value,
        "uncertainty": half_life_prior.uncertainty.value,
        "personal_parameter_fit_available": False,
        "claim_boundary": "Scheduling hypothesis only; not a personalised optimum",
    }


# ─── Reproducibility ────────────────────────────────────────────────


class ReproducibilityRequest(BaseModel):
    """Supply repeated EVS measurements on the same 0–100 scale."""

    model_config = ConfigDict(allow_inf_nan=False)
    evs_scores: list[_Score]


@router.post("/reproducibility")
def check_reproducibility(
    req: ReproducibilityRequest, user_id: str = Depends(get_current_user_id)
) -> Any:
    """Report consistency, the score band and the protocol rotation heuristic."""
    require_biometric_choice(user_id)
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
    """Group biometric inputs for the consent-gated heuristic with heart rate in bpm."""

    model_config = ConfigDict(allow_inf_nan=False)
    rmssd_ms: float
    hf_power: float
    respiratory_rate: float
    heart_rate_bpm: float = 70.0


@router.post("/polyvagal")
def classify_polyvagal(req: PolyvagalRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Classify the polyvagal state from the caller's HRV; needs the biometric choice."""
    require_biometric_choice(user_id)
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


def _washout_store(db: Session = Depends(get_db)) -> WashoutStore:
    """Load the washout tracker lazily for this request.

    Defer the database import until the first request that needs this store.
    """
    from fluctara.intelligence.washout_persistence import WashoutStore

    return WashoutStore(db)


class WashoutPeakRequest(BaseModel):
    """Carry the measured peak in JSON so it stays out of request URLs."""

    peak_evs: float = Field(ge=0, allow_inf_nan=False)


class WashoutBaselineRequest(BaseModel):
    """Pair a nonnegative effect measurement with elapsed hours since the session."""

    model_config = ConfigDict(allow_inf_nan=False)
    measured_effect: float = Field(ge=0)
    hours_since_session: float = Field(ge=0, le=_MAX_DAYS * 24)


@router.post("/washout/{user_id}/peak")
def set_washout_peak_for_user(
    user_id: str,
    req: WashoutPeakRequest,
    caller: str = Depends(get_current_user_id),
    store: WashoutStore = Depends(_washout_store),
) -> Any:
    """Washout peak with explicit user_id in path (SvelteKit frontend pattern).

    The path ``user_id`` is a vestigial contract label — the authenticated token
    subject is authoritative, so the caller only ever touches their own tracker.
    """
    del user_id
    require_biometric_choice(caller)
    return set_washout_peak(req, caller, store)


@router.post("/washout/{user_id}/baseline")
def add_washout_baseline_for_user(
    user_id: str,
    req: WashoutBaselineRequest,
    caller: str = Depends(get_current_user_id),
    store: WashoutStore = Depends(_washout_store),
) -> Any:
    """Washout baseline with explicit user_id in path (SvelteKit frontend pattern).

    The path ``user_id`` is a vestigial contract label — the authenticated token
    subject is authoritative, so the caller only ever touches their own tracker.
    """
    del user_id
    require_biometric_choice(caller)
    return add_washout_baseline(req, caller, store)


@router.get("/washout/{user_id}/remaining")
def washout_remaining_for_user(
    user_id: str,
    hours_since: _Hours = 0.0,
    caller: str = Depends(get_current_user_id),
    store: WashoutStore = Depends(_washout_store),
) -> Any:
    """Washout remaining with explicit user_id in path (SvelteKit frontend pattern).

    The path ``user_id`` is a vestigial contract label — the authenticated token
    subject is authoritative, so the caller only ever reads their own tracker.
    """
    del user_id
    return washout_remaining(caller, hours_since, store)


@router.post("/washout/peak")
def set_washout_peak(
    req: WashoutPeakRequest,
    user_id: str = Depends(get_current_user_id),
    store: WashoutStore = Depends(_washout_store),
) -> Any:
    """Set the reference peak on the authenticated account’s durable tracker."""
    with score_write(user_id, True):
        store.set_peak(user_id, req.peak_evs)
    return {"status": "ok", "peak_evs": req.peak_evs}


@router.post("/washout/baseline")
def add_washout_baseline(
    req: WashoutBaselineRequest,
    user_id: str = Depends(get_current_user_id),
    store: WashoutStore = Depends(_washout_store),
) -> Any:
    """Record an observation and return the fitted half-life in hours when available."""
    with score_write(user_id, True):
        store.record_baseline(user_id, req.measured_effect, req.hours_since_session)
        hl = store.half_life(user_id)
    return {"half_life_hours": round(hl, 1) if hl else None}


@router.get("/washout/remaining")
def washout_remaining(
    user_id: str = Depends(get_current_user_id),
    hours_since: _Hours = 0.0,
    store: WashoutStore = Depends(_washout_store),
) -> Any:
    """Project the caller’s remaining effect, returning zero until a fit is available."""
    return {"effect_remaining": round(store.effect_remaining(user_id, hours_since), 2)}
