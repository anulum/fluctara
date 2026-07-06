# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ARSIS Compatibility
"""Compatibility layer for CCW Standalone ARSIS session intelligence."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from threading import RLock
from typing import Any

from fluctara.config import sibling_db_path

try:
    from fluctara_engine import py_weighted_effectiveness_mean as _rust_weighted_mean

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False

from fluctara.clinical.outcomes import OutcomeTracker, SessionOutcome
from fluctara.intelligence.recommender import ProtocolRecommender
from fluctara.intelligence.session_context import (
    SessionContext,
    compute_readiness_score,
    readiness_recommendation,
)

GOAL_DESCRIPTIONS = {
    "relaxation": "Downshift arousal and stabilise autonomic balance.",
    "focus": "Increase sustained attention and task readiness.",
    "sleep": "Prepare for delta-dominant sleep onset and continuity.",
    "meditation": "Support inward attention and contemplative depth.",
    "creativity": "Bias toward associative, flexible cognition.",
    "energy": "Raise alertness and motivational drive.",
    "stress_relief": "Reduce stress load and improve recovery readiness.",
    "cognitive_enhancement": "Support memory and executive performance.",
    "gamma_stimulation": "Target 40 Hz gamma entrainment protocols.",
}

GOAL_ALIASES = {
    "relax": "relaxation",
    "relaxation": "relaxation",
    "focus": "focus",
    "sleep": "sleep",
    "meditate": "meditation",
    "meditation": "meditation",
    "creativity": "creativity",
    "energy": "energy",
    "stress_relief": "stress_relief",
    "stress-relief": "stress_relief",
    "cognitive_enhancement": "cognitive_enhancement",
    "cognitive-enhancement": "cognitive_enhancement",
    "gamma_stimulation": "gamma_stimulation",
    "gamma-stimulation": "gamma_stimulation",
}


@dataclass(frozen=True)
class ARSISProtocolSpec:
    protocol_name: str
    internal_protocol_id: str
    goal: str
    frequency_hz: float
    duration_minutes: int
    best_times: tuple[str, ...]
    target_states: tuple[str, ...]
    description: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "protocol_name": self.protocol_name,
            "internal_protocol_id": self.internal_protocol_id,
            "goal": self.goal,
            "frequency_hz": self.frequency_hz,
            "duration_minutes": self.duration_minutes,
            "description": self.description,
            "best_times": list(self.best_times),
            "target_states": list(self.target_states),
        }


PROTOCOL_LIBRARY: tuple[ARSISProtocolSpec, ...] = (
    ARSISProtocolSpec(
        protocol_name="alpha_relaxation",
        internal_protocol_id="instant_calm",
        goal="relaxation",
        frequency_hz=10.0,
        duration_minutes=20,
        best_times=("evening", "night"),
        target_states=("stressed", "anxious", "neutral"),
        description="Baseline alpha relaxation protocol.",
    ),
    ARSISProtocolSpec(
        protocol_name="deep_theta_meditation",
        internal_protocol_id="hrv_coherence",
        goal="meditation",
        frequency_hz=6.0,
        duration_minutes=25,
        best_times=("early_morning", "evening"),
        target_states=("calm", "neutral"),
        description="Theta-dominant meditation progression.",
    ),
    ARSISProtocolSpec(
        protocol_name="beta_focus",
        internal_protocol_id="deep_focus",
        goal="focus",
        frequency_hz=18.0,
        duration_minutes=20,
        best_times=("morning", "afternoon"),
        target_states=("alert", "neutral"),
        description="Primary focus and productivity protocol.",
    ),
    ARSISProtocolSpec(
        protocol_name="gamma_40hz_cognitive",
        internal_protocol_id="gamma_boost",
        goal="cognitive_enhancement",
        frequency_hz=40.0,
        duration_minutes=30,
        best_times=("morning", "afternoon"),
        target_states=("alert", "calm"),
        description="40 Hz cognitive enhancement protocol.",
    ),
    ARSISProtocolSpec(
        protocol_name="gamma_40hz_clinical",
        internal_protocol_id="gamma_boost",
        goal="gamma_stimulation",
        frequency_hz=40.0,
        duration_minutes=60,
        best_times=("morning", "afternoon"),
        target_states=("alert", "neutral"),
        description="Clinical-length 40 Hz gamma stimulation session.",
    ),
    ARSISProtocolSpec(
        protocol_name="delta_sleep_prep",
        internal_protocol_id="gentle_relax",
        goal="sleep",
        frequency_hz=2.0,
        duration_minutes=30,
        best_times=("night", "late_night"),
        target_states=("fatigued", "stressed", "neutral"),
        description="Delta-heavy wind-down before sleep.",
    ),
    ARSISProtocolSpec(
        protocol_name="theta_creativity",
        internal_protocol_id="deep_focus",
        goal="creativity",
        frequency_hz=7.5,
        duration_minutes=20,
        best_times=("morning", "afternoon"),
        target_states=("calm", "neutral"),
        description="Theta-alpha crossover for divergent thinking.",
    ),
    ARSISProtocolSpec(
        protocol_name="alpha_stress_relief",
        internal_protocol_id="instant_calm",
        goal="stress_relief",
        frequency_hz=10.0,
        duration_minutes=15,
        best_times=("afternoon", "evening"),
        target_states=("stressed", "anxious"),
        description="Rapid alpha downregulation of acute stress.",
    ),
    ARSISProtocolSpec(
        protocol_name="beta_energy_boost",
        internal_protocol_id="deep_focus",
        goal="energy",
        frequency_hz=22.0,
        duration_minutes=15,
        best_times=("morning", "afternoon"),
        target_states=("fatigued", "neutral"),
        description="Short beta burst for recovery from low energy.",
    ),
    ARSISProtocolSpec(
        protocol_name="smr_calm_focus",
        internal_protocol_id="deep_focus",
        goal="focus",
        frequency_hz=13.0,
        duration_minutes=25,
        best_times=("morning", "afternoon"),
        target_states=("calm", "neutral"),
        description="SMR stabilisation for calm sustained focus.",
    ),
    ARSISProtocolSpec(
        protocol_name="schumann_grounding",
        internal_protocol_id="instant_calm",
        goal="relaxation",
        frequency_hz=7.83,
        duration_minutes=20,
        best_times=("morning", "evening"),
        target_states=("stressed", "neutral"),
        description="Grounding session around the Schumann resonance band.",
    ),
    ARSISProtocolSpec(
        protocol_name="alpha_theta_crossover",
        internal_protocol_id="hrv_coherence",
        goal="meditation",
        frequency_hz=8.0,
        duration_minutes=30,
        best_times=("early_morning", "night"),
        target_states=("calm", "neutral"),
        description="Extended alpha-theta crossover protocol.",
    ),
)


@dataclass
class ARSISUserProfile:
    user_id: str
    preferred_goals: list[str] = field(default_factory=list)
    circadian_preferences: dict[str, Any] = field(default_factory=dict)
    sensitivity_profile: dict[str, float] = field(default_factory=dict)
    session_history: list[dict[str, Any]] = field(default_factory=list)
    outcomes: list[SessionOutcome] = field(default_factory=list)
    effectiveness_scores: dict[str, list[float]] = field(default_factory=dict)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    last_session: datetime | None = None
    total_sessions: int = 0

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable snapshot for durable storage."""
        return {
            "user_id": self.user_id,
            "preferred_goals": list(self.preferred_goals),
            "circadian_preferences": dict(self.circadian_preferences),
            "sensitivity_profile": dict(self.sensitivity_profile),
            "session_history": list(self.session_history),
            "outcomes": [asdict(o) for o in self.outcomes],
            "effectiveness_scores": {k: list(v) for k, v in self.effectiveness_scores.items()},
            "created_at": self.created_at.isoformat(),
            "last_session": self.last_session.isoformat() if self.last_session else None,
            "total_sessions": self.total_sessions,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ARSISUserProfile:
        """Reconstruct a profile from its :meth:`to_dict` snapshot."""
        last = data.get("last_session")
        created = data.get("created_at")
        return cls(
            user_id=data["user_id"],
            preferred_goals=list(data.get("preferred_goals", [])),
            circadian_preferences=dict(data.get("circadian_preferences", {})),
            sensitivity_profile=dict(data.get("sensitivity_profile", {})),
            session_history=list(data.get("session_history", [])),
            outcomes=[SessionOutcome(**o) for o in data.get("outcomes", [])],
            effectiveness_scores={
                k: list(v) for k, v in data.get("effectiveness_scores", {}).items()
            },
            created_at=datetime.fromisoformat(created) if created else datetime.now(UTC),
            last_session=datetime.fromisoformat(last) if last else None,
            total_sessions=int(data.get("total_sessions", 0)),
        )


_CREATE_ARSIS_PROFILES = """
CREATE TABLE IF NOT EXISTS arsis_profiles (
    user_id TEXT PRIMARY KEY,
    profile_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
)
"""


class _ARSISProfileStore:
    """SQLite persistence for ARSIS per-user profiles (in-memory in dev/test)."""

    def __init__(self, db_path: str = ":memory:") -> None:
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(_CREATE_ARSIS_PROFILES)
        self._conn.commit()

    def save(self, profile: ARSISUserProfile) -> None:
        self._conn.execute(
            "INSERT INTO arsis_profiles (user_id, profile_json, updated_at) "
            "VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET "
            "profile_json = excluded.profile_json, updated_at = excluded.updated_at",
            (profile.user_id, json.dumps(profile.to_dict()), datetime.now(UTC).isoformat()),
        )
        self._conn.commit()

    def load(self, user_id: str) -> ARSISUserProfile | None:
        row = self._conn.execute(
            "SELECT profile_json FROM arsis_profiles WHERE user_id = ?", (user_id,)
        ).fetchone()
        if row is None:
            return None
        return ARSISUserProfile.from_dict(json.loads(row["profile_json"]))


class ARSISService:
    """Standalone-compatible session intelligence bridge for FLUCTARA."""

    def __init__(
        self,
        tracker: OutcomeTracker | None = None,
        recommender: ProtocolRecommender | None = None,
        profile_store: _ARSISProfileStore | None = None,
    ) -> None:
        self._tracker = tracker or OutcomeTracker(sibling_db_path("outcomes.db"))
        self._recommender = recommender or ProtocolRecommender()
        self._profiles: dict[str, ARSISUserProfile] = {}
        self._profile_store = profile_store or _ARSISProfileStore(
            sibling_db_path("arsis_profiles.db")
        )
        self._initialized = False
        self._lock = RLock()

    def initialize(self) -> None:
        self._initialized = True

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "status": "ok",
                "service": "arsis",
                "initialized": self._initialized,
                "users": len(self._profiles),
                "tracked_sessions": sum(p.total_sessions for p in self._profiles.values()),
                "available_goals": len(GOAL_DESCRIPTIONS),
                "available_protocols": len(PROTOCOL_LIBRARY),
            }

    def get_recommendations(
        self,
        user_id: str,
        biometrics: dict[str, Any] | None = None,
        requested_goal: str | None = None,
        num_recommendations: int = 3,
    ) -> dict[str, Any]:
        with self._lock:
            profile = self._get_profile(user_id)
            biometrics = biometrics or {}
            now = datetime.now(UTC)
            target_goal = self._select_goal(profile, biometrics, requested_goal, now)
            user_state = self._infer_state(biometrics)
            context = self._build_context(profile, biometrics, now)
            readiness_score = round(compute_readiness_score(context), 1)
            readiness = readiness_recommendation(readiness_score)
            preferences = self._profile_preferences(profile)
            recommender_boosts = {
                rec["protocol_id"]: rec
                for rec in self._recommender.recommend(profile.outcomes, preferences)
            }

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

                time_bucket = self._time_bucket(now)
                if time_bucket in spec.best_times:
                    confidence += 0.10
                    reasons.append(f"Timed for {time_bucket.replace('_', ' ')} use")

                if spec.goal in profile.preferred_goals:
                    confidence += 0.10
                    reasons.append("Matches stored user preference")

                circadian_goal = profile.circadian_preferences.get(f"{time_bucket}_goal")
                if self._normalise_goal(circadian_goal) == spec.goal:
                    confidence += 0.07
                    reasons.append("Aligned with circadian preference")

                history_avg = self._historical_effectiveness(profile, spec)
                if history_avg is not None:
                    confidence += min(0.12, history_avg * 0.12)
                    reasons.append(f"Historical effectiveness {history_avg:.0%}")

                boost = recommender_boosts.get(spec.internal_protocol_id)
                if boost is not None:
                    confidence += float(boost.get("confidence", 0.0)) * 0.18
                    reason = str(boost.get("reason", "Recommended from prior outcomes"))
                    reasons.append(reason)

                confidence += self._biometric_goal_bonus(spec.goal, biometrics)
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
                        "reasoning": reasons[:5],
                        "parameters": {
                            "readiness_score": readiness_score,
                            "readiness_recommendation": readiness,
                            "user_state": user_state,
                            "legacy_compatibility": "ccw_standalone_arsis",
                        },
                        "alternative_protocols": self._alternatives_for(spec),
                        "expected_effectiveness": round(
                            min(0.99, max(0.25, 0.35 + confidence * 0.55)),
                            3,
                        ),
                    }
                )

            scored.sort(key=lambda item: item["confidence"], reverse=True)
            return {
                "user_id": user_id,
                "target_goal": target_goal,
                "user_state": user_state,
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
        with self._lock:
            profile = self._get_profile(user_id)
            normalised_goal = self._normalise_goal(goal) or "focus"
            effectiveness = self._score_hint(profile, protocol, normalised_goal, completed)
            grade = self._grade_for_effectiveness(effectiveness)
            outcome = self._tracker.record(
                protocol_id=protocol,
                duration_s=duration_minutes * 60.0,
                evs_grade=grade,
                evs_avg=round(40.0 + effectiveness * 50.0, 1),
                evs_peak=round(55.0 + effectiveness * 40.0, 1),
                hrv_metrics={"rmssd": round(25.0 + frequency_hz, 2)},
                user_id=user_id,
            )

            now = datetime.now(UTC)
            profile.session_history.append(
                {
                    "session_id": outcome.session_id,
                    "goal": normalised_goal,
                    "protocol": protocol,
                    "duration_minutes": duration_minutes,
                    "frequency_hz": frequency_hz,
                    "completed": completed,
                    "timestamp": now.isoformat(),
                }
            )
            profile.outcomes.insert(0, outcome)
            profile.outcomes = profile.outcomes[:50]
            profile.last_session = now
            profile.total_sessions += 1
            self._persist(profile)

            return {
                "status": "recorded",
                "user_id": user_id,
                "session_id": outcome.session_id,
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
    ) -> dict[str, Any]:
        with self._lock:
            profile = self._get_profile(user_id)
            key = self._normalise_goal(goal_or_protocol) or goal_or_protocol
            series = profile.effectiveness_scores.setdefault(key, [])
            series.append(score)
            del series[:-50]

            for session in reversed(profile.session_history):
                if session["protocol"] == goal_or_protocol or session["goal"] == key:
                    session["effectiveness_score"] = score
                    break

            avg = sum(series) / len(series)
            self._persist(profile)
            return {
                "status": "recorded",
                "user_id": user_id,
                "goal_or_protocol": key,
                "score": round(score, 3),
                "average_score": round(avg, 3),
                "samples": len(series),
            }

    def update_preferences(
        self,
        user_id: str,
        preferred_goals: list[str] | None = None,
        circadian_preferences: dict[str, Any] | None = None,
        sensitivity_profile: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            profile = self._get_profile(user_id)
            if preferred_goals is not None:
                normalised_goals = (self._normalise_goal(goal) for goal in preferred_goals)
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
        with self._lock:
            profile = self._get_profile(user_id)
            sessions = profile.session_history
            completed_sessions = sum(1 for session in sessions if session["completed"])
            completion_rate = completed_sessions / len(sessions) if sessions else 0.0
            score_samples = [
                score for values in profile.effectiveness_scores.values() for score in values
            ]
            goal_counts = Counter(session["goal"] for session in sessions)
            protocol_counts = Counter(session["protocol"] for session in sessions)
            last_session = profile.last_session.isoformat() if profile.last_session else None

            return {
                "user_id": user_id,
                "total_sessions": profile.total_sessions,
                "session_count": profile.total_sessions,
                "sessions": profile.total_sessions,
                "completion_rate": round(completion_rate, 3),
                "average_effectiveness": round(sum(score_samples) / len(score_samples), 3)
                if score_samples
                else 0.0,
                "preferred_goals": profile.preferred_goals,
                "goal_distribution": dict(goal_counts),
                "protocol_distribution": dict(protocol_counts),
                "last_session": last_session,
            }

    def get_available_goals(self) -> dict[str, Any]:
        return {
            "goals": [
                {"id": goal, "name": goal.replace("_", " "), "description": description}
                for goal, description in GOAL_DESCRIPTIONS.items()
            ]
        }

    def get_available_protocols(self) -> dict[str, Any]:
        return {"protocols": [spec.to_dict() for spec in PROTOCOL_LIBRARY]}

    def _get_profile(self, user_id: str) -> ARSISUserProfile:
        profile = self._profiles.get(user_id)
        if profile is None:
            # Rehydrate a returning user's durable profile; new users start fresh.
            profile = self._profile_store.load(user_id) or ARSISUserProfile(user_id=user_id)
            self._profiles[user_id] = profile
        return profile

    def _persist(self, profile: ARSISUserProfile) -> None:
        """Save a mutated profile so it survives a restart."""
        self._profile_store.save(profile)

    @staticmethod
    def _normalise_goal(goal: str | None) -> str | None:
        if goal is None:
            return None
        return GOAL_ALIASES.get(goal.strip().lower())

    @staticmethod
    def _time_bucket(now: datetime) -> str:
        hour = now.hour
        if 5 <= hour < 8:
            return "early_morning"
        if 8 <= hour < 12:
            return "morning"
        if 12 <= hour < 17:
            return "afternoon"
        if 17 <= hour < 21:
            return "evening"
        if 21 <= hour < 24:
            return "night"
        return "late_night"

    @staticmethod
    def _infer_state(biometrics: dict[str, Any]) -> str:
        stress = float(biometrics.get("stress_level") or 50.0)
        recovery = float(biometrics.get("recovery_score") or 50.0)
        battery = float(biometrics.get("body_battery") or 50.0)
        hrv = float(biometrics.get("hrv_rmssd") or 0.0)
        heart_rate = float(biometrics.get("heart_rate") or 70.0)

        if stress >= 70:
            return "stressed"
        if stress >= 50:
            return "anxious"
        if recovery < 40 or battery < 30:
            return "fatigued"
        if hrv >= 50:
            return "calm"
        if heart_rate >= 85:
            return "alert"
        return "neutral"

    def _select_goal(
        self,
        profile: ARSISUserProfile,
        biometrics: dict[str, Any],
        requested_goal: str | None,
        now: datetime,
    ) -> str:
        normalised = self._normalise_goal(requested_goal)
        if normalised:
            return normalised

        bucket = self._time_bucket(now)
        circadian_goal = self._normalise_goal(profile.circadian_preferences.get(f"{bucket}_goal"))
        if circadian_goal:
            return circadian_goal

        user_state = self._infer_state(biometrics)
        if user_state in {"stressed", "anxious"}:
            return "stress_relief"
        if user_state == "fatigued":
            return "sleep" if bucket in {"night", "late_night"} else "relaxation"
        if user_state == "alert":
            return "focus"
        if user_state == "calm" and bucket in {"early_morning", "evening"}:
            return "meditation"
        if profile.preferred_goals:
            return profile.preferred_goals[0]
        return "focus" if bucket in {"morning", "afternoon"} else "relaxation"

    @staticmethod
    def _profile_preferences(profile: ARSISUserProfile) -> dict[str, Any]:
        return {
            "preferred_goals": profile.preferred_goals,
            "circadian_preferences": profile.circadian_preferences,
            "sensitivity_profile": profile.sensitivity_profile,
        }

    @staticmethod
    def _biometric_goal_bonus(goal: str, biometrics: dict[str, Any]) -> float:
        stress = float(biometrics.get("stress_level") or 50.0)
        recovery = float(biometrics.get("recovery_score") or 50.0)
        battery = float(biometrics.get("body_battery") or 50.0)
        sleep_quality = float(biometrics.get("sleep_quality") or 50.0)

        if goal in {"stress_relief", "relaxation"} and stress >= 55:
            return 0.08
        if goal == "sleep" and (sleep_quality < 45 or battery < 35):
            return 0.10
        if goal in {"focus", "cognitive_enhancement"} and recovery >= 65:
            return 0.08
        if goal == "energy" and battery < 50:
            return 0.06
        return 0.0

    def _historical_effectiveness(
        self,
        profile: ARSISUserProfile,
        spec: ARSISProtocolSpec,
    ) -> float | None:
        values: list[float] = []
        for key in (spec.protocol_name, spec.goal, spec.internal_protocol_id):
            scores = profile.effectiveness_scores.get(key)
            if scores:
                values.extend(scores[-5:])
        if not values:
            return None
        if _HAS_RUST:
            weights = [1.0] * len(values)
            return float(_rust_weighted_mean(values, weights))
        return sum(values) / len(values)

    @staticmethod
    def _alternatives_for(spec: ARSISProtocolSpec) -> list[str]:
        return [
            candidate.protocol_name
            for candidate in PROTOCOL_LIBRARY
            if candidate.goal == spec.goal and candidate.protocol_name != spec.protocol_name
        ][:3]

    def _build_context(
        self,
        profile: ARSISUserProfile,
        biometrics: dict[str, Any],
        now: datetime,
    ) -> SessionContext:
        days_since_last = 7.0
        if profile.last_session is not None:
            days_since_last = max(0.0, (now - profile.last_session).total_seconds() / 86400.0)

        recent_sessions = 0
        for session in profile.session_history[-20:]:
            timestamp = datetime.fromisoformat(session["timestamp"])
            if (now - timestamp).total_seconds() <= 7 * 86400:
                recent_sessions += 1

        bucket = self._time_bucket(now)
        aligned_goal = self._normalise_goal(profile.circadian_preferences.get(f"{bucket}_goal"))
        chronotype_alignment = 1.0 if aligned_goal else 0.75

        return SessionContext(
            timestamp=now,
            hour_of_day=now.hour,
            day_of_week=now.weekday(),
            days_since_last_session=days_since_last,
            sessions_last_7_days=recent_sessions,
            pre_hrv_rmssd=float(biometrics.get("hrv_rmssd", 0.0) or 0.0),
            pre_hrv_sdnn=float(biometrics.get("hrv_sdnn", 0.0) or 0.0),
            pre_heart_rate=float(biometrics.get("heart_rate", 0.0) or 0.0),
            estimated_stress=float(biometrics.get("stress_level", 50.0) or 50.0) / 100.0,
            prior_sleep_quality=float(biometrics.get("sleep_quality", 60.0) or 60.0),
            chronotype_alignment=chronotype_alignment,
            total_session_count=profile.total_sessions,
        )

    def _score_hint(
        self,
        profile: ARSISUserProfile,
        protocol: str,
        goal: str,
        completed: bool,
    ) -> float:
        history = self._historical_effectiveness(
            profile,
            next(
                (
                    spec
                    for spec in PROTOCOL_LIBRARY
                    if spec.protocol_name == protocol or spec.internal_protocol_id == protocol
                ),
                ARSISProtocolSpec(
                    protocol_name=protocol,
                    internal_protocol_id=protocol,
                    goal=goal,
                    frequency_hz=10.0,
                    duration_minutes=20,
                    best_times=(),
                    target_states=(),
                    description="Ad hoc protocol record",
                ),
            ),
        )
        if history is not None:
            return history
        return 0.7 if completed else 0.35

    @staticmethod
    def _grade_for_effectiveness(score: float) -> str:
        if score >= 0.85:
            return "A"
        if score >= 0.70:
            return "B"
        if score >= 0.55:
            return "C"
        if score >= 0.40:
            return "D"
        return "F"


_service: ARSISService | None = None


def get_arsis_service() -> ARSISService:
    global _service
    if _service is None:
        _service = ARSISService()
        _service.initialize()
    return _service
