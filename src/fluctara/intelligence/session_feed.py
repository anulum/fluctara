# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session → intelligence feed
"""Flow a completed entrainment session into the Layer-2 intelligence engines.

The optimiser, recommender and predictor persist per-user learning but only learn
from data they are handed. This closes the loop: when a session completes with a
supplied session score, its outcome is fed — once — to the recommender's outcome
tracker, the optimiser bandit (reward at the delivered parameters) and the ARSIS
predictor (the supplied session EVS reward for its recorded frequency band).
Values come from the stored session and recording telemetry; this feed does not
independently verify device measurements, playback or physiological benefit.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fluctara.intelligence import arsis as arsis_module
from fluctara.intelligence.arsis_observations import ScoreSource

if TYPE_CHECKING:
    from fluctara.db.deps import Session as DBSession
    from fluctara.db.sessions import Session, SessionStore

_EEG_BANDS = ("delta", "theta", "alpha", "beta", "gamma")


def band_to_goal(beat_hz: float) -> str:
    """Map a declared beat frequency to an editorial goal label.

    Parameters
    ----------
    beat_hz : float
        Supplied beat frequency in Hz; this helper performs no input validation.

    Returns
    -------
    str
        sleep below 4 Hz, meditation below 8 Hz, relaxation below 13 Hz,
        otherwise focus. These are catalogue labels, not demonstrated effects.
    """
    if beat_hz < 4.0:
        return "sleep"
    if beat_hz < 8.0:
        return "meditation"
    if beat_hz < 13.0:
        return "relaxation"
    return "focus"


def feed_completed_session(db: DBSession, store: SessionStore, session: Session) -> None:
    """Record a completed session's outcome into the intelligence engines.

    No-op unless the session is attributed to a user and carries a final score.
    Idempotency (feeding each completion exactly once) is the caller's
    responsibility — see the session update route's ``intelligence_fed`` guard.

    Parameters
    ----------
    db : DBSession
        Actual database session used to hydrate and persist optimiser learning for the
        session owner.
    store : SessionStore
        Actual session/recording store supplying aggregates for the completed session.
    session : Session
        Stored completion record. A missing owner or final EVS makes the feed a no-op;
        target_hz is required for optimiser/ARSIS learning.
    """
    user_id = session.user_id
    evs = session.evs_avg
    if not user_id or evs is None:
        return

    reward = max(0.0, min(1.0, evs / 100.0))
    agg = store.recording_aggregates(session.id)
    protocol = session.protocol_id or "unknown"

    # Import the route-layer singletons lazily to avoid an import cycle.
    from fluctara.api.v1 import intelligence as intel

    # 1. Recommender — the canonical session-outcome sink (supplied EVS + telemetry).
    band_powers = {b: agg[f"eeg_{b}"] for b in _EEG_BANDS if f"eeg_{b}" in agg}
    hrv = {k: agg[f"hrv_{k}"] for k in ("rmssd", "coherence") if f"hrv_{k}" in agg}
    intel._lazy_tracker().record(
        protocol_id=protocol,
        duration_s=session.duration_s,
        evs_grade=session.evs_grade or "F",
        evs_avg=evs,
        evs_peak=session.evs_peak if session.evs_peak is not None else evs,
        band_powers_avg=band_powers,
        hrv_metrics=hrv or None,
        user_id=user_id,
    )

    beat_hz = agg.get("target_hz")
    if beat_hz is None:
        # Without the delivered frequency the bandit arm and band goal are
        # undefined; the recommender feed above is still complete.
        return

    # 2. Optimiser bandit — reward observed at the delivered parameters.
    from fluctara.intelligence.optimizer import OptimizationGoal
    from fluctara.intelligence.persistence import OptimizerOutcomeStore

    goal = OptimizationGoal.MAXIMIZE_ENTRAINMENT
    params = {
        "beat_frequency": float(beat_hz),
        "modulation_depth": float(agg.get("intensity", 0.7)),
    }
    optimizer = intel._lazy_optimizer()
    intel._ensure_hydrated(optimizer, goal, user_id, db)
    intel._session_rewards[user_id] = OptimizerOutcomeStore(db).append(
        user_id, goal.value, params, reward, source="session_evs"
    )
    optimizer.record_outcome(user_id, goal, params, reward)

    # EVS is a supplied session metric, not a subjective rating or causal benefit.
    arsis_module.get_arsis_service().record_effectiveness(
        user_id=user_id,
        goal_or_protocol=band_to_goal(float(beat_hz)),
        score=reward,
        source=ScoreSource.SESSION_EVS,
        source_ref=session.id,
    )
