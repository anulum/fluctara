# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Adaptive Compatibility
"""Standalone adaptive compatibility backed by FLUCTARA's optimiser core.

The service learns a per-user profile from recorded sessions (modality effectiveness,
response pattern, intensity, ramp and alpha-peak preferences, time-of-day effectiveness)
and feeds one Bayesian optimiser per user, protocol and goal.

Units
    Session scores (entrainment, coherence, comfort, modality scores) arrive either as
    ratios (0–1) or as percentages (above 1, up to 100); 1.0 means 100 %. Profile values
    are kept as ratios. Optimiser scores and insight figures are percentages, clamped to
    0–100 exactly as the compiled engine's ``score_session_record`` clamps them, so both
    backends score a session identically.

Time of day
    Morning is 05:00–11:59, afternoon 12:00–17:59 and evening the rest, in account time.
    When a zone changes, replay retained timestamps in order from neutral period scores
    and the default learning rate. Legacy snapshots used UTC. Explicit profile imports
    supply local scores for the receiving account. Other learned values remain intact.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from statistics import fmean
from threading import RLock
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from fluctara.intelligence.adaptive import BayesianOptimizer, OptimizationGoal
from fluctara.platform.account_time import account_time_zone, session_period

if TYPE_CHECKING:
    from fluctara_engine import py_score_session_record as _rust_score_record
else:
    try:
        from fluctara_engine import py_score_session_record as _rust_score_record
    except ImportError:
        _rust_score_record = None

_HAS_RUST = _rust_score_record is not None


class ResponsePattern(StrEnum):
    """How a user responds to stimulation, as inferred from recorded sessions."""

    AUDIO_DOMINANT = "audio_dominant"
    VISUAL_DOMINANT = "visual_dominant"
    HAPTIC_DOMINANT = "haptic_dominant"
    MULTIMODAL = "multimodal"
    NEUROFEEDBACK = "neurofeedback"
    SLOW_RESPONDER = "slow_responder"
    FAST_RESPONDER = "fast_responder"
    ADAPTIVE = "adaptive"


#: Modalities every profile rates, neutral (0.5) until sessions say otherwise.
DEFAULT_MODALITIES: tuple[str, ...] = (
    "audio_binaural",
    "audio_isochronic",
    "audio_spatial",
    "visual_photic",
    "visual_color",
    "visual_geometric",
    "haptic_apollo",
    "haptic_vibrotactile",
    "neurofeedback_eeg",
    "neurofeedback_hrv",
    "neurofeedback_fnirs",
)


def _neutral_modalities() -> dict[str, float]:
    """Return every default modality at neutral effectiveness."""
    return {modality: 0.5 for modality in DEFAULT_MODALITIES}


@dataclass
class AdaptiveSessionRecord:
    """One recorded session as the service keeps it."""

    session_id: str
    user_id: str
    timestamp: datetime
    protocol_name: str
    duration_seconds: float
    phases_completed: int
    total_phases: int
    peak_entrainment: float
    average_entrainment: float
    final_entrainment: float
    peak_coherence: float
    average_coherence: float
    modality_scores: dict[str, float]
    user_rating: float | None = None
    user_comfort: float | None = None
    parameters: dict[str, Any] = field(default_factory=dict)


@dataclass
class UserProfile:
    """What the service has learned about one user."""

    user_id: str
    created_at: datetime
    updated_at: datetime
    response_pattern: ResponsePattern = ResponsePattern.MULTIMODAL
    optimal_ramp_duration: float = 30.0
    intensity_preference: float = 0.5
    frequency_sensitivity: float = 1.0
    modality_effectiveness: dict[str, float] = field(default_factory=_neutral_modalities)
    morning_effectiveness: float = 0.5
    afternoon_effectiveness: float = 0.5
    evening_effectiveness: float = 0.5
    adaptation_rate: float = 0.1
    sessions_analyzed: int = 0
    individual_alpha_freq: float | None = None
    period_zone: str = "UTC"


def _mean(values: list[float]) -> float:
    """Return the mean of ``values``, or 0 when there are none."""
    return fmean(values) if values else 0.0


def _score_ratio(value: float | None) -> float:
    """Return a ratio (0–1) or percentage (above 1) score as a ratio; ``None`` is 0."""
    if value is None:
        return 0.0
    return value / 100.0 if value > 1.0 else value


def _score_percent(value: float | None) -> float:
    """Return a score as a percentage clamped to 0–100, rounded to three decimals."""
    return round(min(100.0, max(0.0, _score_ratio(value) * 100.0)), 3)


class AdaptiveCompatibilityService:
    """Per-user adaptive profiles, session history and protocol optimisers."""

    PARAMETER_BOUNDS: dict[str, tuple[float, float]] = {
        "intensity": (0.1, 1.0),
        "ramp_duration": (10.0, 120.0),
        "frequency_offset": (-2.0, 2.0),
        "adaptation_rate": (0.01, 0.5),
        "phase_duration_multiplier": (0.5, 2.0),
    }

    DEFAULT_MODALITIES: tuple[str, ...] = DEFAULT_MODALITIES

    MODALITY_SYNERGIES: dict[tuple[str, str], float] = {
        ("audio_binaural", "haptic_apollo"): 0.2,
        ("audio_isochronic", "visual_photic"): 0.25,
        ("visual_geometric", "audio_spatial"): 0.15,
        ("neurofeedback_eeg", "audio_binaural"): 0.2,
        ("neurofeedback_hrv", "haptic_apollo"): 0.25,
        ("visual_photic", "visual_geometric"): -0.1,
        ("audio_binaural", "audio_isochronic"): -0.05,
    }

    TARGET_BONUSES: dict[tuple[str, str], float] = {
        ("theta", "audio_binaural"): 0.15,
        ("theta", "haptic_apollo"): 0.1,
        ("alpha", "audio_binaural"): 0.1,
        ("alpha", "visual_color"): 0.1,
        ("gamma_40", "audio_isochronic"): 0.2,
        ("gamma_40", "visual_photic"): 0.2,
        ("gamma_40", "haptic_vibrotactile"): 0.15,
        ("beta", "audio_isochronic"): 0.1,
        ("beta", "neurofeedback_eeg"): 0.15,
        ("delta", "audio_binaural"): 0.15,
        ("delta", "haptic_apollo"): 0.1,
        ("smr", "neurofeedback_eeg"): 0.2,
        ("focus", "audio_isochronic"): 0.12,
        ("focus", "neurofeedback_eeg"): 0.15,
        ("relaxation", "audio_binaural"): 0.12,
        ("sleep", "haptic_apollo"): 0.12,
        ("sleep", "audio_binaural"): 0.15,
    }

    PROTOCOL_MODALITIES: dict[str, tuple[str, ...]] = {
        "deep_relaxation": ("audio_binaural", "haptic_apollo", "visual_geometric"),
        "peak_focus": ("audio_isochronic", "visual_photic", "neurofeedback_eeg"),
        "gamma_40hz": ("audio_isochronic", "visual_photic", "haptic_vibrotactile"),
        "sleep_preparation": ("audio_binaural", "haptic_apollo"),
        "alpha_reset": ("audio_binaural", "visual_color"),
        "theta_drift": ("audio_binaural", "haptic_apollo"),
    }

    def __init__(self) -> None:
        """Start without profiles, history or optimisers."""
        self._lock = RLock()
        self._profiles: dict[str, UserProfile] = {}
        self._history: dict[str, list[AdaptiveSessionRecord]] = defaultdict(list)
        self._optimizers: dict[tuple[str, str, OptimizationGoal], BayesianOptimizer] = {}

    def erase_user(self, user_id: str) -> int:
        """Erase ``user_id``'s adaptive profile, session history, and optimisers."""
        removed = 0
        with self._lock:
            if self._profiles.pop(user_id, None) is not None:
                removed += 1
            history = self._history.pop(user_id, None)
            if history is not None:
                removed += len(history) or 1
            opt_keys = [key for key in self._optimizers if key[0] == user_id]
            for key in opt_keys:
                del self._optimizers[key]
                removed += 1
        return removed

    def get_or_create_profile(self, user_id: str) -> UserProfile:
        """Return ``user_id``'s profile, creating a neutral one on first use."""
        with self._lock:
            zone = account_time_zone(user_id)
            if user_id not in self._profiles:
                now = datetime.now(UTC)
                self._profiles[user_id] = UserProfile(
                    user_id=user_id,
                    period_zone=zone.key,
                    created_at=now,
                    updated_at=now,
                )
            profile = self._profiles[user_id]
            if profile.period_zone != zone.key:
                profile.morning_effectiveness = 0.5
                profile.afternoon_effectiveness = 0.5
                profile.evening_effectiveness = 0.5
                rate = 0.1
                for record in self._history[user_id]:
                    step = max(0.02, min(0.25, rate))
                    self._learn_period(profile, record, zone, step)
                    rate += step * (float(record.parameters.get("adaptation_rate", rate)) - rate)
                profile.period_zone = zone.key
            return profile

    def get_profile_payload(self, user_id: str) -> dict[str, Any]:
        """Return the user's profile as JSON-ready values."""
        profile = self.get_or_create_profile(user_id)
        return {
            "profile": {
                "user_id": profile.user_id,
                "response_pattern": profile.response_pattern.value,
                "optimal_ramp_duration": round(profile.optimal_ramp_duration, 3),
                "intensity_preference": round(profile.intensity_preference, 3),
                "frequency_sensitivity": round(profile.frequency_sensitivity, 3),
                "modality_effectiveness": {
                    key: round(value, 3) for key, value in profile.modality_effectiveness.items()
                },
                "morning_effectiveness": round(profile.morning_effectiveness, 3),
                "afternoon_effectiveness": round(profile.afternoon_effectiveness, 3),
                "evening_effectiveness": round(profile.evening_effectiveness, 3),
                "individual_alpha_freq": profile.individual_alpha_freq,
                "sessions_analyzed": profile.sessions_analyzed,
            }
        }

    def record_session(self, **payload: Any) -> dict[str, Any]:
        """Store a session, update the profile and feed every goal's optimiser."""
        record = AdaptiveSessionRecord(
            session_id=str(payload["session_id"]),
            user_id=str(payload["user_id"]),
            timestamp=datetime.now(UTC),
            protocol_name=str(payload["protocol_name"]),
            duration_seconds=float(payload["duration_seconds"]),
            phases_completed=int(payload["phases_completed"]),
            total_phases=int(payload["total_phases"]),
            peak_entrainment=float(payload["peak_entrainment"]),
            average_entrainment=float(payload["average_entrainment"]),
            final_entrainment=float(payload["final_entrainment"]),
            peak_coherence=float(payload["peak_coherence"]),
            average_coherence=float(payload["average_coherence"]),
            modality_scores={
                key: float(value) for key, value in dict(payload["modality_scores"]).items()
            },
            user_rating=(
                None if payload.get("user_rating") is None else float(payload["user_rating"])
            ),
            user_comfort=(
                None if payload.get("user_comfort") is None else float(payload["user_comfort"])
            ),
            parameters=dict(payload.get("parameters") or {}),
        )
        with self._lock:
            profile = self.get_or_create_profile(record.user_id)
            self._history[record.user_id].append(record)
            self._update_profile(profile, record)

            params = self._optimizer_params(record, profile)
            for goal in OptimizationGoal:
                optimizer = self._get_optimizer(record.user_id, record.protocol_name, goal)
                optimizer.add_observation(params, self._score_record(record, goal))
            sessions_analyzed = profile.sessions_analyzed

        return {
            "success": True,
            "message": "Session recorded successfully",
            "sessions_analyzed": sessions_analyzed,
        }

    def optimize_protocol(
        self, user_id: str, protocol_name: str, goal: OptimizationGoal
    ) -> dict[str, Any]:
        """Suggest parameters for a protocol; fewer than three sessions give profile defaults."""
        profile = self.get_or_create_profile(user_id)
        relevant = [item for item in self._history[user_id] if item.protocol_name == protocol_name]
        rationale: list[str] = []

        if len(relevant) < 3:
            rationale.append(f"Insufficient session history ({len(relevant)}/3)")
            return self._default_optimization(profile, protocol_name, goal, rationale)

        optimizer = self._get_optimizer(user_id, protocol_name, goal)
        suggestion = optimizer.suggest(exploration=0.15)
        params = self._apply_goal_adjustments(suggestion.params, goal, profile)
        effectiveness_factor, time_note = self._time_of_day_factor(profile)
        rationale.extend([f"Optimized for goal: {goal.value}", time_note, suggestion.rationale])
        if profile.individual_alpha_freq is not None and "alpha" in protocol_name.lower():
            params["frequency_offset"] = round(profile.individual_alpha_freq - 10.0, 3)
            rationale.append(f"Applied IAF adjustment: {profile.individual_alpha_freq:.2f} Hz")
        return {
            "base_protocol": protocol_name,
            "optimized_parameters": {key: round(value, 3) for key, value in params.items()},
            "predicted_effectiveness": round(suggestion.predicted_score * effectiveness_factor, 3),
            "confidence": round(suggestion.confidence, 3),
            "rationale": rationale,
            "alternative_protocols": self._suggest_alternatives(profile, protocol_name),
        }

    def recommend_modalities(
        self, user_id: str, target_state: str, max_modalities: int = 4
    ) -> list[dict[str, Any]]:
        """Rank modalities for a target state by effectiveness, target bonus and synergy."""
        profile = self.get_or_create_profile(user_id)
        scores: dict[str, float] = {}
        for modality in self.DEFAULT_MODALITIES:
            base = profile.modality_effectiveness.get(modality, 0.5)
            bonus = self.TARGET_BONUSES.get((target_state, modality), 0.0)
            synergy = 0.0
            for selected, _score in sorted(scores.items(), key=lambda item: -item[1])[:3]:
                synergy += self.MODALITY_SYNERGIES.get((selected, modality), 0.0)
                synergy += self.MODALITY_SYNERGIES.get((modality, selected), 0.0)
            scores[modality] = base + bonus + synergy

        ranked = sorted(scores.items(), key=lambda item: -item[1])[: max(1, max_modalities)]
        return [
            {
                "modality": modality,
                "score": round(score, 3),
                "recommended_intensity": round(
                    min(1.0, max(0.1, profile.intensity_preference * (0.8 + 0.4 * score))), 3
                ),
                "user_effectiveness": round(profile.modality_effectiveness.get(modality, 0.5), 3),
            }
            for modality, score in ranked
        ]

    def generate_custom_protocol(
        self, user_id: str, target_state: str, duration_minutes: float, goal: OptimizationGoal
    ) -> dict[str, Any]:
        """Build a phased protocol for a target state, shaped by the goal and the profile."""
        profile = self.get_or_create_profile(user_id)
        modalities = self.recommend_modalities(user_id, target_state, max_modalities=5)
        if goal == OptimizationGoal.DEEP_STATE:
            phase_structure = [
                ("preparation", 0.15, target_state),
                ("induction", 0.2, target_state),
                ("deepening", 0.4, target_state),
                ("integration", 0.15, "alpha"),
                ("return", 0.1, "alpha"),
            ]
        elif goal == OptimizationGoal.QUICK_RECOVERY:
            phase_structure = [
                ("activation", 0.3, target_state),
                ("sustained", 0.5, target_state),
                ("return", 0.2, "alpha"),
            ]
        else:
            phase_structure = [
                ("warmup", 0.15, "alpha"),
                ("induction", 0.25, target_state),
                ("sustained", 0.45, target_state),
                ("return", 0.15, "alpha"),
            ]

        total_seconds = duration_minutes * 60.0
        ramp_duration = profile.optimal_ramp_duration
        if profile.response_pattern is ResponsePattern.SLOW_RESPONDER:
            ramp_duration *= 1.5
        elif profile.response_pattern is ResponsePattern.FAST_RESPONDER:
            ramp_duration *= 0.7

        phases = []
        for name, proportion, state in phase_structure:
            phase_duration = total_seconds * proportion
            phases.append(
                {
                    "name": name,
                    "duration_seconds": round(phase_duration, 3),
                    "target_state": state,
                    "ramp_duration": round(min(ramp_duration, phase_duration * 0.3), 3),
                    "modalities": [
                        {
                            "modality": item["modality"],
                            "intensity": item["recommended_intensity"],
                            "enabled": True,
                        }
                        for item in modalities[:4]
                    ],
                }
            )

        frequency_adjustment = 0.0
        if profile.individual_alpha_freq is not None and target_state in {"alpha", "smr"}:
            frequency_adjustment = round(profile.individual_alpha_freq - 10.0, 3)

        return {
            "name": f"Custom {target_state.title()} Protocol",
            "description": f"Personalized {target_state} protocol optimized for {goal.value}",
            "user_id": user_id,
            "total_duration": round(total_seconds, 3),
            "phases": phases,
            "adaptation_strategy": "pid",
            "frequency_adjustment": frequency_adjustment,
            "generated_at": datetime.now(UTC).isoformat(),
            "profile_confidence": round(min(1.0, profile.sessions_analyzed / 10.0), 3),
        }

    def get_user_insights(self, user_id: str) -> dict[str, Any]:
        """Summarise the user's history in percentages with recommendations."""
        profile = self.get_or_create_profile(user_id)
        history = self._history[user_id]
        if not history:
            return {
                "user_id": user_id,
                "sessions_completed": 0,
                "insights": ["No session history available yet"],
                "recommendations": ["Complete a few sessions to build your profile"],
            }

        avg_entrainment = round(
            _mean([_score_percent(item.average_entrainment) for item in history]), 3
        )
        best_session = max(history, key=lambda item: _score_percent(item.average_entrainment))
        best_modality = max(profile.modality_effectiveness.items(), key=lambda item: item[1])[0]
        time_buckets: dict[str, list[float]] = {"morning": [], "afternoon": [], "evening": []}
        zone = ZoneInfo(profile.period_zone)
        for session in history:
            period = session_period(session.timestamp, zone)
            time_buckets[period].append(_score_percent(session.average_entrainment))
        best_time = max(time_buckets.items(), key=lambda item: _mean(item[1]))[0]
        insights = [
            f"Your response pattern: {profile.response_pattern.value}",
            f"Average entrainment score: {avg_entrainment:.1f}",
            f"Best performing modality: {best_modality}",
            f"Optimal session time: {best_time}",
        ]
        if profile.individual_alpha_freq is not None:
            insights.append(
                f"Your individual alpha frequency: {profile.individual_alpha_freq:.2f} Hz"
            )
        recommendations = []
        if profile.response_pattern is ResponsePattern.SLOW_RESPONDER:
            recommendations.append("Consider longer session durations for better results")
        if avg_entrainment < 50:
            recommendations.append("Try increasing intensity gradually")
            recommendations.append(f"Focus on {best_modality} which works best for you")
        if profile.modality_effectiveness.get("neurofeedback_eeg", 0.0) > 0.6:
            recommendations.append("You respond well to neurofeedback-based protocols")
        if not recommendations:
            recommendations.append(
                "Current protocol tuning is stable; continue building session history"
            )
        return {
            "user_id": user_id,
            "sessions_completed": len(history),
            "average_entrainment": avg_entrainment,
            "best_session": {
                "protocol": best_session.protocol_name,
                "score": _score_percent(best_session.average_entrainment),
                "date": best_session.timestamp.isoformat(),
            },
            "response_pattern": profile.response_pattern.value,
            "optimal_intensity": round(profile.intensity_preference, 3),
            "individual_alpha_freq": profile.individual_alpha_freq,
            "best_modality": best_modality,
            "best_time_of_day": best_time,
            "insights": insights,
            "recommendations": recommendations,
        }

    def export_profile(self, user_id: str) -> dict[str, Any]:
        """Return the user's profile in the import format with the session count."""
        profile = self.get_or_create_profile(user_id)
        return {
            "profile": {
                "user_id": profile.user_id,
                "created_at": profile.created_at.isoformat(),
                "updated_at": profile.updated_at.isoformat(),
                "response_pattern": profile.response_pattern.value,
                "optimal_ramp_duration": round(profile.optimal_ramp_duration, 3),
                "intensity_preference": round(profile.intensity_preference, 3),
                "frequency_sensitivity": round(profile.frequency_sensitivity, 3),
                "modality_effectiveness": {
                    key: round(value, 3) for key, value in profile.modality_effectiveness.items()
                },
                "individual_alpha_freq": profile.individual_alpha_freq,
                "sessions_analyzed": profile.sessions_analyzed,
                "morning_effectiveness": round(profile.morning_effectiveness, 3),
                "afternoon_effectiveness": round(profile.afternoon_effectiveness, 3),
                "evening_effectiveness": round(profile.evening_effectiveness, 3),
                "adaptation_rate": round(profile.adaptation_rate, 3),
            },
            "session_count": len(self._history[user_id]),
            "exported_at": datetime.now(UTC).isoformat(),
        }

    def import_profile(self, data: dict[str, Any], owner: str) -> bool:
        """Install an exported profile for ``owner``.

        The authenticated owner decides which account the profile lands on; a
        ``user_id`` inside the payload is ignored, so an imported document
        cannot retarget another account (the same token-scoping rule the
        sibling routes apply to path and body user ids).
        """
        profile_data = dict(data.get("profile") or {})
        if not profile_data:
            return False
        now = datetime.now(UTC)
        new_profile = UserProfile(
            user_id=owner,
            period_zone=account_time_zone(owner).key,
            created_at=self._parse_datetime(profile_data.get("created_at"), now),
            updated_at=now,
            response_pattern=ResponsePattern(
                profile_data.get("response_pattern", ResponsePattern.MULTIMODAL.value)
            ),
            optimal_ramp_duration=float(profile_data.get("optimal_ramp_duration", 30.0)),
            intensity_preference=float(profile_data.get("intensity_preference", 0.5)),
            frequency_sensitivity=float(profile_data.get("frequency_sensitivity", 1.0)),
            modality_effectiveness={
                key: float(value)
                for key, value in dict(profile_data.get("modality_effectiveness") or {}).items()
            }
            or _neutral_modalities(),
            morning_effectiveness=float(profile_data.get("morning_effectiveness", 0.5)),
            afternoon_effectiveness=float(profile_data.get("afternoon_effectiveness", 0.5)),
            evening_effectiveness=float(profile_data.get("evening_effectiveness", 0.5)),
            adaptation_rate=float(profile_data.get("adaptation_rate", 0.1)),
            sessions_analyzed=int(profile_data.get("sessions_analyzed", 0)),
            individual_alpha_freq=(
                None
                if profile_data.get("individual_alpha_freq") is None
                else float(profile_data["individual_alpha_freq"])
            ),
        )
        with self._lock:
            self._profiles[owner] = new_profile
        return True

    def has_user(self, user_id: str) -> bool:
        """Whether this process already holds live state for ``user_id``."""
        with self._lock:
            return user_id in self._profiles

    def restore_user(
        self,
        profile: UserProfile,
        entries: list[tuple[AdaptiveSessionRecord, dict[str, float]]],
    ) -> None:
        """Install persisted state for one user (a live user is left untouched).

        ``entries`` pairs each session record with the optimiser parameters
        resolved for it when it was recorded; replaying the pair rebuilds the
        per-(protocol, goal) optimisers exactly, because scores are a pure
        function of the record and the parameter snapshot carries the
        profile-state dependence.
        """
        with self._lock:
            if profile.user_id in self._profiles:
                return
            self._profiles[profile.user_id] = profile
            for record, params in entries:
                self._history[profile.user_id].append(record)
                for goal in OptimizationGoal:
                    self._get_optimizer(
                        profile.user_id, record.protocol_name, goal
                    ).add_observation(params, self._score_record(record, goal))

    def last_replay_entry(self, user_id: str) -> tuple[AdaptiveSessionRecord, dict[str, float]]:
        """Return the newest recorded session and its resolved optimiser parameters.

        Valid immediately after :meth:`record_session` — the profile has not
        moved since the optimisers were fed, so the recomputed parameters equal
        the observed ones. Raises ``IndexError`` when the user has no history.
        """
        with self._lock:
            record = self._history[user_id][-1]
            return record, self._optimizer_params(record, self.get_or_create_profile(user_id))

    def _get_optimizer(
        self, user_id: str, protocol_name: str, goal: OptimizationGoal
    ) -> BayesianOptimizer:
        """Return the optimiser of one user, protocol and goal, creating it on first use."""
        key = (user_id, protocol_name, goal)
        if key not in self._optimizers:
            self._optimizers[key] = BayesianOptimizer(self.PARAMETER_BOUNDS)
        return self._optimizers[key]

    @staticmethod
    def _learn_period(
        profile: UserProfile, record: AdaptiveSessionRecord, zone: ZoneInfo, learning_rate: float
    ) -> None:
        """Apply one session to its local period without touching other profile state."""
        period = session_period(record.timestamp, zone)
        effectiveness = _score_ratio(record.average_entrainment)
        if period == "morning":
            profile.morning_effectiveness += learning_rate * (
                effectiveness - profile.morning_effectiveness
            )
        elif period == "afternoon":
            profile.afternoon_effectiveness += learning_rate * (
                effectiveness - profile.afternoon_effectiveness
            )
        else:
            profile.evening_effectiveness += learning_rate * (
                effectiveness - profile.evening_effectiveness
            )

    def _update_profile(self, profile: UserProfile, record: AdaptiveSessionRecord) -> None:
        """Move the profile toward the session by the user's learning rate."""
        learning_rate = max(0.02, min(0.25, profile.adaptation_rate))
        for modality, value in record.modality_scores.items():
            current = profile.modality_effectiveness.get(modality, 0.5)
            score = _score_ratio(value)
            profile.modality_effectiveness[modality] = current + learning_rate * (score - current)

        profile.response_pattern = self._classify_response_pattern(
            profile.modality_effectiveness,
            record.duration_seconds,
        )
        self._learn_period(profile, record, ZoneInfo(profile.period_zone), learning_rate)

        if record.user_comfort is not None:
            comfort = _score_ratio(record.user_comfort)
            if comfort > 0.7:
                profile.intensity_preference = min(1.0, profile.intensity_preference + 0.05)
            elif comfort < 0.3:
                profile.intensity_preference = max(0.1, profile.intensity_preference - 0.05)

        if "ramp_duration" in record.parameters:
            ramp = float(record.parameters["ramp_duration"])
            profile.optimal_ramp_duration += learning_rate * (ramp - profile.optimal_ramp_duration)
        if "adaptation_rate" in record.parameters:
            target_rate = float(record.parameters["adaptation_rate"])
            profile.adaptation_rate += learning_rate * (target_rate - profile.adaptation_rate)
        if "frequency_offset" in record.parameters:
            freq_offset = abs(float(record.parameters["frequency_offset"]))
            profile.frequency_sensitivity += learning_rate * (
                freq_offset - profile.frequency_sensitivity
            )
        alpha_peak = record.parameters.get("alpha_peak")
        if alpha_peak is not None:
            alpha_value = float(alpha_peak)
            if profile.individual_alpha_freq is None:
                profile.individual_alpha_freq = alpha_value
            else:
                profile.individual_alpha_freq += learning_rate * (
                    alpha_value - profile.individual_alpha_freq
                )

        profile.sessions_analyzed += 1
        profile.updated_at = datetime.now(UTC)

    def _optimizer_params(
        self, record: AdaptiveSessionRecord, profile: UserProfile
    ) -> dict[str, float]:
        """Return the optimiser parameters of a session, filling gaps from the profile."""
        params = dict(record.parameters)
        intensity = float(params.get("intensity", profile.intensity_preference))
        duration_min = max(record.duration_seconds / 60.0, 1.0)
        return {
            "intensity": min(1.0, max(0.1, intensity)),
            "ramp_duration": float(params.get("ramp_duration", profile.optimal_ramp_duration)),
            "frequency_offset": float(params.get("frequency_offset", 0.0)),
            "adaptation_rate": float(params.get("adaptation_rate", profile.adaptation_rate)),
            "phase_duration_multiplier": float(
                params.get(
                    "phase_duration_multiplier",
                    record.duration_seconds / (duration_min * 60.0),
                )
            ),
        }

    _GOAL_TO_U8: dict[OptimizationGoal, int] = {
        OptimizationGoal.MAXIMIZE_ENTRAINMENT: 0,
        OptimizationGoal.MAXIMIZE_COHERENCE: 1,
        OptimizationGoal.BALANCE_COMFORT: 2,
        OptimizationGoal.MINIMIZE_TIME: 3,
        OptimizationGoal.DEEP_STATE: 4,
    }

    def _score_record(self, record: AdaptiveSessionRecord, goal: OptimizationGoal) -> float:
        """Score a session for ``goal`` with the compiled engine or its identical NumPy rule."""
        peak_entrainment = _score_percent(record.peak_entrainment)
        avg_entrainment = _score_percent(record.average_entrainment)
        final_entrainment = _score_percent(record.final_entrainment)
        peak_coherence = _score_percent(record.peak_coherence)
        comfort = _score_percent(record.user_comfort)
        if _HAS_RUST:
            metrics = [
                peak_entrainment,
                avg_entrainment,
                final_entrainment,
                peak_coherence,
                comfort,
                record.duration_seconds,
            ]
            return float(_rust_score_record(self._GOAL_TO_U8.get(goal, 255), metrics))
        duration_min = max(record.duration_seconds / 60.0, 1.0)
        if goal is OptimizationGoal.MAXIMIZE_ENTRAINMENT:
            return peak_entrainment * 0.6 + avg_entrainment * 0.4
        if goal is OptimizationGoal.MAXIMIZE_COHERENCE:
            return peak_coherence
        if goal is OptimizationGoal.BALANCE_COMFORT:
            return avg_entrainment * 0.5 + comfort * 0.5
        if goal is OptimizationGoal.MINIMIZE_TIME:
            return (avg_entrainment / duration_min) * 100.0
        if goal is OptimizationGoal.DEEP_STATE:
            return peak_entrainment * 0.8 + peak_coherence * 0.2
        return avg_entrainment * 0.5 + final_entrainment * 0.5

    def _default_optimization(
        self,
        profile: UserProfile,
        protocol_name: str,
        goal: OptimizationGoal,
        rationale: list[str],
    ) -> dict[str, Any]:
        """Return profile-based parameters when the history is too short to optimise."""
        params = {
            "intensity": profile.intensity_preference,
            "ramp_duration": profile.optimal_ramp_duration,
            "frequency_offset": 0.0,
            "adaptation_rate": profile.adaptation_rate,
            "phase_duration_multiplier": 1.0,
        }
        params = self._apply_goal_adjustments(params, goal, profile)
        if profile.response_pattern is ResponsePattern.SLOW_RESPONDER:
            params["ramp_duration"] *= 1.5
            params["phase_duration_multiplier"] = 1.3
            rationale.append("Extended durations for slow responder")
        elif profile.response_pattern is ResponsePattern.FAST_RESPONDER:
            params["ramp_duration"] *= 0.7
            params["phase_duration_multiplier"] = 0.8
            rationale.append("Reduced durations for fast responder")
        return {
            "base_protocol": protocol_name,
            "optimized_parameters": {key: round(value, 3) for key, value in params.items()},
            "predicted_effectiveness": round(self._time_of_day_factor(profile)[0] * 50.0, 3),
            "confidence": 0.3,
            "rationale": rationale,
            "alternative_protocols": self._suggest_alternatives(profile, protocol_name),
        }

    def _apply_goal_adjustments(
        self,
        params: dict[str, float],
        goal: OptimizationGoal,
        profile: UserProfile,
    ) -> dict[str, float]:
        """Return ``params`` shifted toward what ``goal`` needs."""
        adjusted = dict(params)
        if goal is OptimizationGoal.MAXIMIZE_ENTRAINMENT:
            adjusted["intensity"] = min(1.0, adjusted["intensity"] * 1.2)
            adjusted["adaptation_rate"] = min(0.5, adjusted["adaptation_rate"] * 1.3)
        elif goal is OptimizationGoal.MINIMIZE_TIME:
            adjusted["ramp_duration"] = max(10.0, adjusted["ramp_duration"] * 0.6)
            adjusted["phase_duration_multiplier"] = max(
                0.5, adjusted["phase_duration_multiplier"] * 0.7
            )
        elif goal is OptimizationGoal.MAXIMIZE_COHERENCE:
            adjusted["intensity"] = max(0.1, adjusted["intensity"] * 0.9)
            adjusted["adaptation_rate"] = max(0.01, adjusted["adaptation_rate"] * 0.8)
        elif goal is OptimizationGoal.BALANCE_COMFORT:
            adjusted["intensity"] = profile.intensity_preference
            adjusted["ramp_duration"] = max(30.0, adjusted["ramp_duration"])
        elif goal is OptimizationGoal.DEEP_STATE:
            adjusted["phase_duration_multiplier"] = min(
                2.0, adjusted["phase_duration_multiplier"] * 1.5
            )
            adjusted["ramp_duration"] = min(120.0, adjusted["ramp_duration"] * 1.5)
        else:  # QUICK_RECOVERY, the remaining goal; tests pin the goal set.
            adjusted["ramp_duration"] = max(10.0, adjusted["ramp_duration"] * 0.5)
            adjusted["intensity"] = max(0.3, adjusted["intensity"] * 0.8)
        return adjusted

    def _time_of_day_factor(self, profile: UserProfile) -> tuple[float, str]:
        """Return the profile's effectiveness for the account's current period and a note."""
        period = session_period(datetime.now(UTC), ZoneInfo(profile.period_zone))
        if period == "morning":
            return profile.morning_effectiveness, "Applied morning effectiveness adjustment"
        if period == "afternoon":
            return profile.afternoon_effectiveness, "Applied afternoon effectiveness adjustment"
        return profile.evening_effectiveness, "Applied evening effectiveness adjustment"

    def _suggest_alternatives(self, profile: UserProfile, current_protocol: str) -> list[str]:
        """Return the two other catalogue protocols whose modalities suit the user best."""
        candidates = [name for name in self.PROTOCOL_MODALITIES if name != current_protocol]
        ranked = sorted(
            candidates,
            key=lambda name: self._protocol_profile_match(profile, name),
            reverse=True,
        )
        return ranked[:2]

    def _protocol_profile_match(self, profile: UserProfile, protocol_name: str) -> float:
        """Return the user's mean effectiveness over a catalogue protocol's modalities."""
        modalities = self.PROTOCOL_MODALITIES[protocol_name]
        return _mean([profile.modality_effectiveness.get(name, 0.5) for name in modalities])

    def _classify_response_pattern(
        self, modality_effectiveness: dict[str, float], duration_seconds: float
    ) -> ResponsePattern:
        """Classify the user by modality group spread, dominance and session length."""
        audio_avg = _mean(
            [value for key, value in modality_effectiveness.items() if "audio" in key]
        )
        visual_avg = _mean(
            [value for key, value in modality_effectiveness.items() if "visual" in key]
        )
        haptic_avg = _mean(
            [value for key, value in modality_effectiveness.items() if "haptic" in key]
        )
        neuro_avg = _mean(
            [value for key, value in modality_effectiveness.items() if "neuro" in key]
        )
        group_scores = {
            ResponsePattern.AUDIO_DOMINANT: audio_avg,
            ResponsePattern.VISUAL_DOMINANT: visual_avg,
            ResponsePattern.HAPTIC_DOMINANT: haptic_avg,
            ResponsePattern.NEUROFEEDBACK: neuro_avg,
        }
        spread = max(group_scores.values()) - min(group_scores.values())
        if spread < 0.08:
            if duration_seconds <= 600:
                return ResponsePattern.FAST_RESPONDER
            if duration_seconds >= 1800:
                return ResponsePattern.SLOW_RESPONDER
            return ResponsePattern.MULTIMODAL
        dominant, score = max(group_scores.items(), key=lambda item: item[1])
        if score > 0.72:
            return dominant
        if spread > 0.2 and duration_seconds > 1200:
            return ResponsePattern.ADAPTIVE
        return ResponsePattern.MULTIMODAL

    def _parse_datetime(self, value: Any, fallback: datetime) -> datetime:
        """Return an ISO timestamp as an aware datetime; empty values give ``fallback``."""
        if not value:
            return fallback
        parsed = datetime.fromisoformat(str(value))
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=UTC)
        return parsed


_SERVICE_LOCK = RLock()
_service: AdaptiveCompatibilityService | None = None


def get_adaptive_service() -> AdaptiveCompatibilityService:
    """Return the process-wide adaptive service."""
    global _service
    with _SERVICE_LOCK:
        if _service is None:
            _service = AdaptiveCompatibilityService()
        return _service


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s adaptive compatibility state if the service was initialised."""
    with _SERVICE_LOCK:
        service = _service
    if service is None:
        return 0
    return service.erase_user(user_id)
