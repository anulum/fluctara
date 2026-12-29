# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ARSIS Compatibility
"""Editorial ARSIS recommendations with explicit observation provenance."""

from __future__ import annotations

import math
import uuid
from collections import Counter
from collections.abc import Callable
from copy import deepcopy
from datetime import UTC, datetime, tzinfo
from pathlib import Path
from threading import RLock
from typing import Any

from fluctara.config import sibling_db_path
from fluctara.first_use import made_once
from fluctara.intelligence.arsis_catalogue import (
    GOAL_ALIASES as GOAL_ALIASES,
)
from fluctara.intelligence.arsis_catalogue import (
    GOAL_DESCRIPTIONS as GOAL_DESCRIPTIONS,
)
from fluctara.intelligence.arsis_catalogue import (
    PROTOCOL_LIBRARY as PROTOCOL_LIBRARY,
)
from fluctara.intelligence.arsis_catalogue import (
    ARSISProtocolSpec as ARSISProtocolSpec,
)
from fluctara.intelligence.arsis_context import (
    biometric_goal_bonus,
    infer_state,
    normalise_goal,
    select_goal,
    time_bucket,
)
from fluctara.intelligence.arsis_observations import ScoreObservation, ScoreSource, mean_score
from fluctara.intelligence.arsis_profiles import (
    ARSISUserProfile as ARSISUserProfile,
)
from fluctara.intelligence.arsis_profiles import (
    _ARSISProfileStore,
)


class ARSISService:
    """Standalone-compatible session intelligence bridge for FLUCTARA."""

    def __init__(
        self,
        profile_store: _ARSISProfileStore | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        """Open the durable metadata/observation store without a clinical writer.

        Parameters
        ----------
        profile_store : _ARSISProfileStore | None
            Actual profile store; omission opens the configured sibling database.
            Clinical-writer/recommender constructor injection is retired.
        clock : Callable[[], datetime] | None
            Source of the current aware instant; omission reads the system clock in UTC.
        """
        self._clock: Callable[[], datetime] = clock or (lambda: datetime.now(UTC))
        self._profiles: dict[str, ARSISUserProfile] = {}
        self._profile_store = profile_store or _ARSISProfileStore(
            sibling_db_path("arsis_profiles.db")
        )
        self._initialized = False
        self._lock = RLock()

    def initialize(self) -> None:
        """Mark the metadata service ready for its public API callers."""
        self._initialized = True

    def close(self) -> None:
        """Release this service's durable profile-store connection."""
        with self._lock:
            self._profile_store.close()
            self._initialized = False

    def export_user(self, user_id: str) -> dict[str, Any] | None:
        """``user_id``'s profile for an access export, read from storage; ``None`` without one."""
        with self._lock:
            profile = self._profile_store.load(user_id)
            return None if profile is None else profile.to_dict()

    def forget_session_scores(self, user_id: str) -> int:
        """Remove sourced EVS observations while preserving ratings and preferences."""
        with self._lock, self._profile_store.reserve_write():
            profile = self._profile_store.load(user_id)
            self._profiles.pop(user_id, None)
            if profile is None:
                return 0
            before = len(profile.score_observations)
            profile.score_observations = [
                item
                for item in profile.score_observations
                if item.source != ScoreSource.SESSION_EVS
            ]
            removed = before - len(profile.score_observations)
            if removed:
                self._persist(profile)
            return removed

    def forget_user(self, user_id: str) -> int:
        """Delete ``user_id``'s stored profile and drop it from this process; 1 when one existed.

        Account erasure uses this (since 2026-11-24); before, no rights component reached
        ``arsis_profiles.db``.
        """
        with self._lock:
            cached = self._profiles.pop(user_id, None)
            stored = self._profile_store.delete(user_id)
        return int(cached is not None or stored)

    def status(self, *, owner: str | None = None) -> dict[str, Any]:
        """Report service availability and counts of profiles loaded this process.

        Parameters
        ----------
        owner : str | None
            Restrict counts to this cached account. Omit for the internal process summary.

        Returns
        -------
        dict[str, Any]
            Readiness flag and counts for profiles loaded in this process, rather than a
            census of the whole durable database.
        """
        with self._lock:
            if owner is None:
                users = len(self._profiles)
                sessions = sum(p.total_sessions for p in self._profiles.values())
            else:
                profile = self._profiles.get(owner)
                users = int(profile is not None)
                sessions = profile.total_sessions if profile is not None else 0
            return {
                "status": "ok",
                "service": "arsis",
                "initialized": self._initialized,
                "users": users,
                "tracked_sessions": sessions,
                "available_goals": len(GOAL_DESCRIPTIONS),
                "available_protocols": len(PROTOCOL_LIBRARY),
            }

    def get_recommendations(
        self,
        user_id: str,
        biometrics: dict[str, float | None] | None = None,
        requested_goal: str | None = None,
        num_recommendations: int = 3,
        *,
        context_source: str = "caller_supplied",
        time_zone: tzinfo | None = None,
    ) -> dict[str, Any]:
        """Rank editorial suggestions; return unknown clinical predictions.

        Biometrics are caller-supplied context. The compatibility confidence
        field is an editorial rank, not a calibrated probability of benefit.
        Only explicitly sourced user ratings contribute to historical rank.

        Parameters
        ----------
        user_id : str
            Owner of the durable profile; HTTP callers obtain this from authentication.
        biometrics : dict[str, float | None] | None
            Supplied context: HRV RMSSD/SDNN in ms, heart_rate in BPM and
            stress/recovery/sleep/body_battery on 0–100 scales. Missing values remain
            unknown; these inputs do not establish device provenance.
        requested_goal : str | None
            Existing goal or alias to prioritise; unknown names fall through to editorial
            selection.
        num_recommendations : int
            Maximum suggestions returned; HTTP validation permits 1–10.
        context_source : str
            Origin label echoed in recommendation parameters; it does not verify measurement
            provenance.
        time_zone : tzinfo | None
            The account's local time zone; the time-of-day goal and bucket use the local hour
            in it. ``None`` means UTC (an account that has not set one).

        Returns
        -------
        dict[str, Any]
            Ranked editorial controls and reasons. confidence_kind is editorial_rank;
            readiness_score and expected_effectiveness are None. Missing context remains
            unknown. ``time_zone`` and ``local_time`` name the clock the choice used.
        """
        with self._lock:
            profile = self._get_profile(user_id)
            biometrics = biometrics or {}
            now = self._clock().astimezone(time_zone or UTC)
            target_goal = select_goal(
                profile.preferred_goals,
                profile.circadian_preferences,
                biometrics,
                requested_goal,
                now,
            )
            user_state = infer_state(biometrics)
            # There is no qualified readiness or clinical-effectiveness predictor.
            readiness_score = None
            readiness = "Readiness prediction unavailable"

            scored: list[dict[str, Any]] = []
            for spec in PROTOCOL_LIBRARY:
                confidence = 0.18
                reasons = [readiness]

                if spec.goal == target_goal:
                    confidence += 0.28
                    reasons.append(f"Matches requested or inferred goal: {target_goal}")

                if user_state in spec.target_states:
                    confidence += 0.14
                    reasons.append(f"Fits current inferred state: {user_state}")

                bucket = time_bucket(now)
                if bucket in spec.best_times:
                    confidence += 0.10
                    reasons.append(f"Timed for {bucket.replace('_', ' ')} use")

                if spec.goal in profile.preferred_goals:
                    confidence += 0.10
                    reasons.append("Matches stored user preference")

                circadian_goal = profile.circadian_preferences.get(f"{bucket}_goal")
                if normalise_goal(circadian_goal) == spec.goal:
                    confidence += 0.07
                    reasons.append("Aligned with circadian preference")

                history_avg, user_mean, evs_mean = self._historical_effectiveness_with_provenance(
                    profile, spec
                )
                if history_avg is not None:
                    confidence += min(0.12, history_avg * 0.12)
                    if user_mean is not None and evs_mean is not None:
                        reasons.append(
                            f"User rating mean {user_mean:.0%} & session EVS mean {evs_mean:.0%}"
                        )
                    elif user_mean is not None:
                        reasons.append(f"User rating mean {user_mean:.0%}")
                    else:
                        assert evs_mean is not None
                        reasons.append(f"Session EVS mean {evs_mean:.0%}")

                sensitivity_delta = self._sensitivity_adjustment(profile.sensitivity_profile, spec)
                if sensitivity_delta < 0.0:
                    confidence += sensitivity_delta
                    reasons.append("Adjusted for stored sensitivity profile")

                confidence += biometric_goal_bonus(spec.goal, biometrics)
                confidence = max(0.05, min(0.99, confidence))

                scored.append(
                    {
                        "goal": spec.goal,
                        "protocol_name": spec.protocol_name,
                        "protocol": spec.protocol_name,
                        "internal_protocol_id": spec.internal_protocol_id,
                        "frequency_hz": spec.frequency_hz,
                        "duration_minutes": spec.duration_minutes,
                        "confidence": round(confidence, 3),
                        "confidence_kind": "editorial_rank",
                        "rank_score": round(confidence, 3),
                        "reasoning": reasons[:5],
                        "parameters": {
                            "readiness_score": readiness_score,
                            "context_source": context_source,
                            "provided_biometrics": sorted(
                                k for k, v in biometrics.items() if v is not None
                            ),
                            "readiness_recommendation": readiness,
                            "user_state": user_state,
                            "history_provenance": {
                                "user_rating_mean": round(user_mean, 3)
                                if user_mean is not None
                                else None,
                                "session_evs_mean": round(evs_mean, 3)
                                if evs_mean is not None
                                else None,
                            },
                            "sensitivity_adjustment": round(sensitivity_delta, 3),
                            "legacy_compatibility": "ccw_standalone_arsis",
                        },
                        "alternative_protocols": self._alternatives_for(spec),
                        "expected_effectiveness": None,
                    }
                )

            scored.sort(key=lambda item: item["confidence"], reverse=True)
            return {
                "user_id": user_id,
                "time_zone": str(now.tzinfo),
                "local_time": now.isoformat(),
                "target_goal": target_goal,
                "user_state": user_state,
                "user_state_kind": "editorial_context",
                "readiness_score": readiness_score,
                "recommendations": scored[:num_recommendations],
            }

    def record_session(
        self,
        user_id: str,
        goal: str,
        protocol: str,
        duration_minutes: int,
        frequency_hz: float,
        completed: bool = True,
    ) -> dict[str, Any]:
        """Persist caller-reported session metadata without inventing measurements.

        Completion and frequency do not establish an EVS grade or HRV value.
        This operation never writes to the clinical outcome tracker.

        Parameters
        ----------
        user_id : str
            Owner of the durable profile; HTTP callers obtain this from authentication.
        goal : str
            Editorial goal or alias; metadata recording falls back to focus for unknown
            goals.
        protocol : str
            Caller-reported protocol label, retained without asserting actual delivery.
        duration_minutes : int
            Caller-reported duration in minutes, at least one for metadata records.
        frequency_hz : float
            Caller-reported frequency in Hz, finite and positive for metadata records.
        completed : bool
            Reported completion flag; it does not imply a physiological outcome.

        Returns
        -------
        dict[str, Any]
            Recorded metadata with generated session_id and
            observation_source=session_metadata. The clinical outcome store is untouched.

        Raises
        ------
        ValueError
            Duration is less than one minute or frequency is nonfinite/nonpositive.

        Notes
        -----
        ``sqlite3.Error`` — Durable read/write fails. ARSIS mutations publish cache
        changes only after a successful save.
        """
        if duration_minutes < 1 or not math.isfinite(frequency_hz) or frequency_hz <= 0:
            raise ValueError("Session duration and frequency must be finite and positive")
        with self._lock, self._profile_store.reserve_write():
            profile = deepcopy(self._get_profile(user_id))
            normalised_goal = normalise_goal(goal) or "focus"
            session_id = uuid.uuid4().hex[:16]

            now = datetime.now(UTC)
            profile.session_history.append(
                {
                    "session_id": session_id,
                    "goal": normalised_goal,
                    "protocol": protocol,
                    "duration_minutes": duration_minutes,
                    "frequency_hz": frequency_hz,
                    "completed": completed,
                    "timestamp": now.isoformat(),
                    "observation_source": "session_metadata",
                }
            )
            profile.last_session = now
            profile.total_sessions += 1
            self._persist(profile)

            return {
                "status": "recorded",
                "user_id": user_id,
                "session_id": session_id,
                "observation_source": "session_metadata",
                "goal": normalised_goal,
                "protocol": protocol,
                "duration_minutes": duration_minutes,
                "frequency_hz": frequency_hz,
                "completed": completed,
            }

    def record_effectiveness(
        self,
        user_id: str,
        goal_or_protocol: str,
        score: float,
        *,
        source: ScoreSource = ScoreSource.USER_RATING,
        source_ref: str | None = None,
    ) -> dict[str, Any]:
        """Record a bounded observation with its source and original reference.

        HTTP rating routes always use USER_RATING. The completed-session feed
        uses SESSION_EVS and must provide the originating session ID. A session
        EVS reward is not attached to an unrelated metadata-only session.

        Parameters
        ----------
        user_id : str
            Owner of the durable profile; HTTP callers obtain this from authentication.
        goal_or_protocol : str
            Goal alias or protocol key whose source-specific score series is updated.
        score : float
            Finite subjective rating on 0–1; a session feed instead supplies EVS/100 on the
            same bounded scale.
        source : ScoreSource
            Recording path. USER_RATING is subjective; SESSION_EVS requires source_ref and
            identifies supplied session data.
        source_ref : str | None
            Original session identifier for SESSION_EVS; optional for a subjective rating.

        Returns
        -------
        dict[str, Any]
            Source-labelled score, original reference, count and mean for this key and
            source. A failed SQL save propagates before cache publication.

        Notes
        -----
        ``ValueError`` — Score is nonfinite/outside 0–1, source is unrecognised or
        SESSION_EVS lacks its reference.

        ``sqlite3.Error`` — Durable read/write fails. ARSIS mutations publish cache
        changes only after a successful save.
        """
        observation = ScoreObservation(
            key=normalise_goal(goal_or_protocol) or goal_or_protocol,
            score=score,
            source=source,
            recorded_at=datetime.now(UTC).isoformat(),
            source_ref=source_ref,
        )
        with self._lock, self._profile_store.reserve_write():
            profile = deepcopy(self._get_profile(user_id))
            key = observation.key
            profile.score_observations.append(observation)

            if observation.source == ScoreSource.USER_RATING:
                for session in reversed(profile.session_history):
                    if session.get("observation_source") != "session_metadata":
                        continue
                    if session["protocol"] == goal_or_protocol or session["goal"] == key:
                        session["effectiveness_score"] = score
                        session["effectiveness_source"] = observation.source.value
                        break

            series = [
                item.score
                for item in profile.score_observations
                if item.key == key and item.source == observation.source
            ]
            avg = sum(series) / len(series)
            self._persist(profile)
            return {
                "status": "recorded",
                "user_id": user_id,
                "goal_or_protocol": key,
                "score": round(score, 3),
                "observation_source": observation.source.value,
                "source_ref": source_ref,
                "average_score": round(avg, 3),
                "samples": len(series),
            }

    def get_preferences(self, user_id: str) -> dict[str, Any]:
        """Read an independent preference snapshot without a durable write.

        Parameters
        ----------
        user_id : str
            Authenticated profile owner. HTTP routes derive this from the session.

        Returns
        -------
        dict[str, Any]
            Owner, ordered goals, scheduling data and scalar preferences. Unknown
            retained scheduling keys remain present. The returned mappings do not
            share mutable objects with the service's loaded profile.

        Notes
        -----
        ``sqlite3.Error`` — The durable profile cannot be read. No default replaces a
        failed read.
        """
        with self._lock:
            profile = self._get_profile(user_id)
            return deepcopy(
                {
                    "status": "ok",
                    "user_id": user_id,
                    "preferred_goals": profile.preferred_goals,
                    "circadian_preferences": profile.circadian_preferences,
                    "sensitivity_profile": profile.sensitivity_profile,
                }
            )

    def update_preferences(
        self,
        user_id: str,
        preferred_goals: list[str] | None = None,
        circadian_preferences: dict[str, Any] | None = None,
        sensitivity_profile: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """Persist editorial goal, scheduling and sensitivity preferences.

        Parameters
        ----------
        user_id : str
            Owner of the durable profile; HTTP callers obtain this from authentication.
        preferred_goals : list[str] | None
            Ordered goal aliases. None leaves the list unchanged; supplied unknown aliases
            are removed.
        circadian_preferences : dict[str, Any] | None
            Scheduling keys such as morning_goal. Updates merge into stored preferences.
        sensitivity_profile : dict[str, float] | None
            Caller-defined scalar preferences, stored by key without physiological
            interpretation.

        Returns
        -------
        dict[str, Any]
            Updated owner preferences after durable save; None inputs preserve existing
            fields.

        Notes
        -----
        ``sqlite3.Error`` — Durable read/write fails. ARSIS mutations publish cache
        changes only after a successful save.
        """
        with self._lock, self._profile_store.reserve_write():
            profile = deepcopy(self._get_profile(user_id))
            if preferred_goals is not None:
                normalised_goals = (normalise_goal(goal) for goal in preferred_goals)
                profile.preferred_goals = [goal for goal in normalised_goals if goal]
            if circadian_preferences is not None:
                profile.circadian_preferences.update(circadian_preferences)
            if sensitivity_profile is not None:
                profile.sensitivity_profile.update(sensitivity_profile)

            self._persist(profile)
            return {
                "status": "updated",
                "user_id": user_id,
                "preferred_goals": profile.preferred_goals,
                "circadian_preferences": profile.circadian_preferences,
                "sensitivity_profile": profile.sensitivity_profile,
            }

    def get_user_stats(self, user_id: str) -> dict[str, Any]:
        """Report metadata counts and separate source-specific score summaries.

        average_effectiveness is a compatibility alias for the user-rating
        mean, or null when no sourced rating exists. Legacy values are retained
        and counted as unverified, never mixed into that mean.

        Parameters
        ----------
        user_id : str
            Owner of the durable profile; HTTP callers obtain this from authentication.

        Returns
        -------
        dict[str, Any]
            Metadata counts, distributions and separate
            user_rating/session_evs/legacy_unknown summaries. Empty source means are None;
            average_effectiveness aliases only sourced user ratings.
        """
        with self._lock:
            profile = self._get_profile(user_id)
            sessions = profile.session_history
            completed_sessions = sum(1 for session in sessions if session["completed"])
            completion_rate = completed_sessions / len(sessions) if sessions else 0.0
            ratings = [
                item.score
                for item in profile.score_observations
                if item.source == ScoreSource.USER_RATING
            ]
            session_evs = [
                item.score
                for item in profile.score_observations
                if item.source == ScoreSource.SESSION_EVS
            ]
            legacy_scores = [s for series in profile.effectiveness_scores.values() for s in series]
            goal_counts = Counter(session["goal"] for session in sessions)
            protocol_counts = Counter(session["protocol"] for session in sessions)
            last_session = profile.last_session.isoformat() if profile.last_session else None

            return {
                "user_id": user_id,
                "total_sessions": profile.total_sessions,
                "session_count": profile.total_sessions,
                "sessions": profile.total_sessions,
                "completion_rate": round(completion_rate, 3),
                "average_effectiveness": round(sum(ratings) / len(ratings), 3) if ratings else None,
                "average_effectiveness_source": "user_rating",
                "score_summaries": {
                    "user_rating": self._score_summary(ratings),
                    "session_evs": self._score_summary(session_evs),
                    "legacy_unknown": self._score_summary(legacy_scores),
                },
                "legacy_unverified_outcomes": len(profile.outcomes),
                "preferred_goals": profile.preferred_goals,
                "goal_distribution": dict(goal_counts),
                "protocol_distribution": dict(protocol_counts),
                "last_session": last_session,
            }

    def get_available_goals(self) -> dict[str, Any]:
        """List editorial goal labels without promises of clinical benefit.

        Returns
        -------
        dict[str, Any]
            goals list with stable ids, names and editorial descriptions, without
            clinical-benefit promises.
        """
        return {
            "goals": [
                {"id": goal, "name": goal.replace("_", " "), "description": description}
                for goal, description in GOAL_DESCRIPTIONS.items()
            ]
        }

    def get_available_protocols(self) -> dict[str, Any]:
        """List declared protocol controls without claiming actual delivery.

        Returns
        -------
        dict[str, Any]
            protocols list with declared Hz/minute controls and editorial tags; no actual
            delivery is asserted.
        """
        return {"protocols": [spec.to_dict() for spec in PROTOCOL_LIBRARY]}

    @staticmethod
    def _score_summary(values: list[float]) -> dict[str, int | float | None]:
        return {
            "samples": len(values),
            "mean": round(sum(values) / len(values), 3) if values else None,
        }

    def _get_profile(self, user_id: str) -> ARSISUserProfile:
        # Another process may have withdrawn consent since our last read.
        profile = self._profile_store.load(user_id) or ARSISUserProfile(user_id=user_id)
        self._profiles[user_id] = profile
        return profile

    def _persist(self, profile: ARSISUserProfile) -> None:
        """Save a mutated profile so it survives a restart."""
        self._profile_store.save(profile)
        self._profiles[profile.user_id] = profile

    def _historical_effectiveness_with_provenance(
        self,
        profile: ARSISUserProfile,
        spec: ARSISProtocolSpec,
    ) -> tuple[float | None, float | None, float | None]:
        """Compute weighted historical effectiveness blending user ratings and session EVS.

        Parameters
        ----------
        profile : ARSISUserProfile
            Owner profile holding source-tagged score observations.
        spec : ARSISProtocolSpec
            Candidate protocol specification.

        Returns
        -------
        tuple[float | None, float | None, float | None]
            ``(blended_mean, user_rating_mean, session_evs_mean)`` where legacy
            unverified scores are strictly excluded.
        """
        rating_values: list[float] = []
        evs_values: list[float] = []
        for key in (spec.protocol_name, spec.goal, spec.internal_protocol_id):
            ratings = [
                observation.score
                for observation in profile.score_observations
                if observation.source == ScoreSource.USER_RATING and observation.key == key
            ]
            evs_scores = [
                observation.score
                for observation in profile.score_observations
                if observation.source == ScoreSource.SESSION_EVS and observation.key == key
            ]
            rating_values.extend(ratings[-5:])
            evs_values.extend(evs_scores[-5:])
        user_mean = mean_score(rating_values)
        evs_mean = mean_score(evs_values)
        if user_mean is not None and evs_mean is not None:
            blended = (user_mean * 1.0 + evs_mean * 0.7) / 1.7
            return blended, user_mean, evs_mean
        if user_mean is not None:
            return user_mean, user_mean, None
        if evs_mean is not None:
            return evs_mean, None, evs_mean
        return None, None, None

    @staticmethod
    def _sensitivity_adjustment(
        sensitivity_profile: dict[str, float],
        spec: ARSISProtocolSpec,
    ) -> float:
        """Compute bounded negative editorial rank adjustment from sensitivity profile.

        Parameters
        ----------
        sensitivity_profile : dict[str, float]
            Caller-stored sensitivity preferences (``max_frequency_hz``,
            ``high_frequency_sensitivity``, ``gamma_sensitivity``).
        spec : ARSISProtocolSpec
            Candidate protocol specification.

        Returns
        -------
        float
            Non-positive editorial rank adjustment in ``[-0.25, 0.0]``.
        """
        if not sensitivity_profile:
            return 0.0
        penalty = 0.0
        max_freq = sensitivity_profile.get("max_frequency_hz")
        if max_freq is not None and max_freq > 0.0 and spec.frequency_hz > max_freq:
            penalty -= 0.18
        hf_sens = max(
            float(sensitivity_profile.get("high_frequency_sensitivity", 0.0)),
            float(sensitivity_profile.get("gamma_sensitivity", 0.0)),
        )
        if hf_sens > 0.0 and spec.frequency_hz >= 30.0:
            penalty -= min(1.0, hf_sens) * 0.15
        return max(-0.25, penalty)

    @staticmethod
    def _alternatives_for(spec: ARSISProtocolSpec) -> list[str]:
        return [
            candidate.protocol_name
            for candidate in PROTOCOL_LIBRARY
            if candidate.goal == spec.goal and candidate.protocol_name != spec.protocol_name
        ][:3]


_service: ARSISService | None = None


def existing_arsis_service() -> ARSISService | None:
    """Return the service when profiles can exist: the live one, or one over an existing database.

    ``None`` when the service was never made and ``arsis_profiles.db`` does not exist, so a
    rights job does not create an empty database.
    """
    if _service is None and not Path(sibling_db_path("arsis_profiles.db")).is_file():
        return None
    return get_arsis_service()


def reset_arsis_service() -> None:
    """Close and drop the process's ARSIS service, for isolated app and test lifecycles."""
    global _service
    if _service is not None:
        _service.close()
    _service = None


@made_once
def get_arsis_service() -> ARSISService:
    """Resolve the metadata/observation service backed by the configured sibling DB.

    Returns
    -------
    ARSISService
        Process singleton backed by the configured sibling arsis_profiles.db, created and
        marked initialised on first access.
    """
    global _service
    if _service is None:
        _service = ARSISService()
        _service.initialize()
    return _service
