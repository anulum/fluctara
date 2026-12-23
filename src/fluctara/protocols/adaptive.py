# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Adaptive Protocol Tuner
"""Adaptive protocol tuner: learns from session history to optimize protocol parameters."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo

from fluctara.platform.account_time import account_time_zone, session_period


class ResponsePattern(StrEnum):
    """Which modality or speed a user responds to best, as the profile classifies it."""

    AUDIO_DOMINANT = "audio_dominant"
    VISUAL_DOMINANT = "visual_dominant"
    HAPTIC_DOMINANT = "haptic_dominant"
    MULTIMODAL = "multimodal"
    NEUROFEEDBACK = "neurofeedback"
    SLOW_RESPONDER = "slow_responder"
    FAST_RESPONDER = "fast_responder"


class OptimizationGoal(StrEnum):
    """What an optimisation favours; it adjusts the suggested parameters."""

    MAXIMIZE_ENTRAINMENT = "maximize_entrainment"
    MINIMIZE_TIME = "minimize_time"
    MAXIMIZE_COHERENCE = "maximize_coherence"
    BALANCE_COMFORT = "balance_comfort"
    DEEP_STATE = "deep_state"
    QUICK_RECOVERY = "quick_recovery"


@dataclass
class SessionRecord:
    """One completed session: protocol, duration in seconds, entrainment, scores and parameters."""

    session_id: str
    user_id: str
    timestamp: datetime
    protocol_name: str
    duration_s: float
    avg_entrainment: float
    peak_entrainment: float = 0.0
    peak_coherence: float = 0.0
    modality_scores: dict[str, float] = field(default_factory=dict)
    user_comfort: float | None = None
    eeg_alpha_peak: float | None = None
    parameters: dict[str, float] = field(default_factory=dict)


@dataclass
class AdaptiveProfile:
    """A user's learned preferences: response pattern, ramp, intensity, modality and time-of-day."""

    user_id: str
    response_pattern: ResponsePattern = ResponsePattern.MULTIMODAL
    optimal_ramp_s: float = 30.0
    intensity_pref: float = 0.5
    modality_effectiveness: dict[str, float] = field(default_factory=dict)
    morning_eff: float = 0.5
    afternoon_eff: float = 0.5
    evening_eff: float = 0.5
    iaf_hz: float | None = None
    sessions_analyzed: int = 0
    period_zone: str = "UTC"


@dataclass
class ProtocolOptimization:
    """Suggested parameters for a protocol with predicted effectiveness, confidence and reasons."""

    base_protocol: str
    parameters: dict[str, float]
    predicted_effectiveness: float
    confidence: float
    rationale: list[str]
    alternatives: list[str]


# Modality synergy matrix (pair -> bonus)
_SYNERGIES: dict[tuple[str, str], float] = {
    ("audio_binaural", "haptic"): 0.2,
    ("audio_isochronic", "visual_photic"): 0.25,
    ("visual_geometric", "audio_spatial"): 0.15,
    ("neurofeedback_eeg", "audio_binaural"): 0.2,
    ("neurofeedback_hrv", "haptic"): 0.25,
}

# State-modality bonuses
_STATE_BONUSES: dict[tuple[str, str], float] = {
    ("theta", "audio_binaural"): 0.15,
    ("alpha", "audio_binaural"): 0.1,
    ("alpha", "visual_color"): 0.1,
    ("gamma_40", "audio_isochronic"): 0.2,
    ("gamma_40", "visual_photic"): 0.2,
    ("beta", "audio_isochronic"): 0.1,
    ("delta", "audio_binaural"): 0.15,
}

_DEFAULT_MODALITIES = [
    "audio_binaural",
    "audio_isochronic",
    "audio_spatial",
    "visual_photic",
    "visual_color",
    "visual_geometric",
    "haptic",
    "neurofeedback_eeg",
    "neurofeedback_hrv",
]

_PARAM_BOUNDS: dict[str, tuple[float, float]] = {
    "intensity": (0.1, 1.0),
    "ramp_s": (10.0, 120.0),
    "freq_offset_hz": (-2.0, 2.0),
    "phase_duration_mult": (0.5, 2.0),
}

_PROTOCOL_MODALITIES: dict[str, list[str]] = {
    "deep_relaxation": ["audio_binaural", "haptic", "visual_geometric"],
    "peak_focus": ["audio_isochronic", "visual_photic", "neurofeedback_eeg"],
    "gamma_40hz": ["audio_isochronic", "visual_photic", "haptic"],
    "sleep_preparation": ["audio_binaural", "haptic"],
}

_LR = 0.1  # Exponential moving average learning rate
_MIN_SESSIONS = 3  # Before Bayesian optimization kicks in


class AdaptiveProtocolTuner:
    """Learns from session history to optimize protocol parameters per user."""

    def __init__(self) -> None:
        """Start with no profiles, histories or observations."""
        self._profiles: dict[str, AdaptiveProfile] = {}
        self._history: dict[str, list[SessionRecord]] = {}
        self._observations: dict[str, list[tuple[dict[str, float], float]]] = {}

    def get_profile(self, user_id: str) -> AdaptiveProfile:
        """Return the user's profile, creating one with every modality at 0.5 on first use."""
        zone = account_time_zone(user_id)
        if user_id not in self._profiles:
            self._profiles[user_id] = AdaptiveProfile(
                user_id=user_id,
                period_zone=zone.key,
                modality_effectiveness={m: 0.5 for m in _DEFAULT_MODALITIES},
            )
        profile = self._profiles[user_id]
        if profile.period_zone != zone.key:
            profile.morning_eff = profile.afternoon_eff = profile.evening_eff = 0.5
            for record in self._history.get(user_id, []):
                self._learn_period(profile, record, zone)
            profile.period_zone = zone.key
        return profile

    def record_session(self, record: SessionRecord) -> None:
        """Add a session to the history, update the profile and keep its parameters and score."""
        profile = self.get_profile(record.user_id)
        self._history.setdefault(record.user_id, []).append(record)
        self._update_profile(profile, record)

        key = f"{record.user_id}_{record.protocol_name}"
        self._observations.setdefault(key, []).append((record.parameters, record.avg_entrainment))

    def optimize(
        self,
        user_id: str,
        protocol: str,
        goal: OptimizationGoal = OptimizationGoal.MAXIMIZE_ENTRAINMENT,
    ) -> ProtocolOptimization:
        """Suggest parameters for ``protocol``.

        With fewer than three recorded sessions of it the profile's defaults are used, otherwise
        the parameters of the best-scoring session; then the goal adjusts them, an alpha protocol
        follows the user's IAF, and the prediction is the best score times the time-of-day factor
        (50 with no sessions).
        """
        profile = self.get_profile(user_id)
        key = f"{user_id}_{protocol}"
        obs = self._observations.get(key, [])
        rationale: list[str] = []

        if len(obs) < _MIN_SESSIONS:
            rationale.append(
                f"Insufficient data ({len(obs)}/{_MIN_SESSIONS}), using profile defaults"
            )
            params = self._defaults_from_profile(profile)
        else:
            params = self._best_observed(obs)
            rationale.append(f"Based on {len(obs)} sessions")

        params = self._apply_goal(params, goal, profile)
        rationale.append(f"Goal: {goal.value}")

        period, tod_mult = self._tod_period_and_mult(profile)
        rationale.append(f"{period} response multiplier {tod_mult:.2f} applied to prediction")

        if profile.iaf_hz and "alpha" in protocol.lower():
            params["freq_offset_hz"] = profile.iaf_hz - 10.0
            rationale.append(f"IAF adjustment: {profile.iaf_hz:.1f} Hz")

        confidence = min(1.0, len(obs) / 10)
        best_score = max((s for _, s in obs), default=50.0)
        predicted = best_score * tod_mult if obs else 50.0

        alternatives = self._suggest_alternatives(profile, protocol)

        return ProtocolOptimization(
            base_protocol=protocol,
            parameters=params,
            predicted_effectiveness=round(predicted, 1),
            confidence=round(confidence, 2),
            rationale=rationale,
            alternatives=alternatives,
        )

    def recommend_modalities(
        self, user_id: str, target_state: str, max_n: int = 4
    ) -> list[dict[str, Any]]:
        """Rank modalities for a target state by learned effectiveness plus the state bonus."""
        profile = self.get_profile(user_id)
        scored: list[tuple[str, float]] = []
        for m in _DEFAULT_MODALITIES:
            base = profile.modality_effectiveness.get(m, 0.5)
            bonus = _STATE_BONUSES.get((target_state, m), 0.0)
            scored.append((m, base + bonus))
        scored.sort(key=lambda x: -x[1])
        return [
            {
                "modality": m,
                "score": round(s, 3),
                "intensity": round(profile.intensity_pref * (0.8 + 0.4 * s), 2),
            }
            for m, s in scored[:max_n]
        ]

    def get_insights(self, user_id: str) -> dict[str, Any]:
        """Summarise the user's history: average entrainment, best session and best modality."""
        profile = self.get_profile(user_id)
        history = self._history.get(user_id, [])
        if not history:
            return {
                "user_id": user_id,
                "sessions": 0,
                "insights": ["No session history yet"],
            }

        avg_ent = sum(s.avg_entrainment for s in history) / len(history)
        best = max(history, key=lambda s: s.avg_entrainment)
        best_mod = "unknown"
        if profile.modality_effectiveness:
            best_mod = max(
                profile.modality_effectiveness, key=lambda k: profile.modality_effectiveness[k]
            )

        return {
            "user_id": user_id,
            "sessions": len(history),
            "avg_entrainment": round(avg_ent, 1),
            "response_pattern": profile.response_pattern.value,
            "best_modality": best_mod,
            "best_session": {"protocol": best.protocol_name, "score": best.avg_entrainment},
            "iaf_hz": profile.iaf_hz,
        }

    # -- internal --

    @staticmethod
    def _learn_period(profile: AdaptiveProfile, rec: SessionRecord, zone: ZoneInfo) -> None:
        """Learn only the time-of-day score, also used when replaying in a new zone."""
        eff = rec.avg_entrainment / 100.0
        period = session_period(rec.timestamp, zone)
        if period == "morning":
            profile.morning_eff += _LR * (eff - profile.morning_eff)
        elif period == "afternoon":
            profile.afternoon_eff += _LR * (eff - profile.afternoon_eff)
        else:
            profile.evening_eff += _LR * (eff - profile.evening_eff)

    def _update_profile(self, profile: AdaptiveProfile, rec: SessionRecord) -> None:
        for m, score in rec.modality_scores.items():
            cur = profile.modality_effectiveness.get(m, 0.5)
            profile.modality_effectiveness[m] = cur + _LR * (score - cur)

        if rec.modality_scores:
            profile.response_pattern = self._classify(rec.modality_scores)

        self._learn_period(profile, rec, ZoneInfo(profile.period_zone))

        if rec.user_comfort is not None:
            if rec.user_comfort > 0.7:
                profile.intensity_pref = min(1.0, profile.intensity_pref + 0.05)
            elif rec.user_comfort < 0.3:
                profile.intensity_pref = max(0.1, profile.intensity_pref - 0.05)

        if rec.eeg_alpha_peak is not None:
            if profile.iaf_hz is None:
                profile.iaf_hz = rec.eeg_alpha_peak
            else:
                profile.iaf_hz += _LR * (rec.eeg_alpha_peak - profile.iaf_hz)

        profile.sessions_analyzed += 1

    def _classify(self, scores: dict[str, float]) -> ResponsePattern:
        def _cat_avg(keyword: str) -> float:
            vals = [v for k, v in scores.items() if keyword in k]
            return sum(vals) / len(vals) if vals else 0.0

        cats = {
            ResponsePattern.AUDIO_DOMINANT: _cat_avg("audio"),
            ResponsePattern.VISUAL_DOMINANT: _cat_avg("visual"),
            ResponsePattern.HAPTIC_DOMINANT: _cat_avg("haptic"),
            ResponsePattern.NEUROFEEDBACK: _cat_avg("neuro"),
        }
        vals = list(cats.values())
        mean = sum(vals) / len(vals)
        variance = sum((v - mean) ** 2 for v in vals) / len(vals)
        if variance < 0.05:
            return ResponsePattern.MULTIMODAL
        return max(cats, key=lambda k: cats[k])

    def _defaults_from_profile(self, profile: AdaptiveProfile) -> dict[str, float]:
        params = {
            "intensity": profile.intensity_pref,
            "ramp_s": profile.optimal_ramp_s,
            "freq_offset_hz": 0.0,
            "phase_duration_mult": 1.0,
        }
        if profile.response_pattern == ResponsePattern.SLOW_RESPONDER:
            params["ramp_s"] *= 1.5
            params["phase_duration_mult"] = 1.3
        elif profile.response_pattern == ResponsePattern.FAST_RESPONDER:
            params["ramp_s"] *= 0.7
            params["phase_duration_mult"] = 0.8
        return params

    def _best_observed(self, obs: list[tuple[dict[str, float], float]]) -> dict[str, float]:
        best_params, _ = max(obs, key=lambda x: x[1])
        return (
            dict(best_params)
            if best_params
            else self._defaults_from_profile(AdaptiveProfile(user_id=""))
        )

    def _apply_goal(
        self, params: dict[str, float], goal: OptimizationGoal, profile: AdaptiveProfile
    ) -> dict[str, float]:
        p = dict(params)
        if goal == OptimizationGoal.MAXIMIZE_ENTRAINMENT:
            p["intensity"] = min(1.0, p.get("intensity", 0.5) * 1.2)
        elif goal == OptimizationGoal.MINIMIZE_TIME:
            p["ramp_s"] = max(10.0, p.get("ramp_s", 30.0) * 0.6)
            p["phase_duration_mult"] = max(0.5, p.get("phase_duration_mult", 1.0) * 0.7)
        elif goal == OptimizationGoal.MAXIMIZE_COHERENCE:
            p["intensity"] = p.get("intensity", 0.5) * 0.9
        elif goal == OptimizationGoal.BALANCE_COMFORT:
            p["intensity"] = profile.intensity_pref
            p["ramp_s"] = max(30.0, p.get("ramp_s", 30.0))
        elif goal == OptimizationGoal.DEEP_STATE:
            p["phase_duration_mult"] = min(2.0, p.get("phase_duration_mult", 1.0) * 1.5)
            p["ramp_s"] = min(120.0, p.get("ramp_s", 30.0) * 1.5)
        elif goal == OptimizationGoal.QUICK_RECOVERY:
            p["ramp_s"] = max(10.0, p.get("ramp_s", 30.0) * 0.5)
            p["intensity"] = max(0.3, p.get("intensity", 0.5) * 0.8)
        return p

    def _tod_period_and_mult(self, profile: AdaptiveProfile) -> tuple[str, float]:
        """Return current time-of-day period and its learned effectiveness multiplier.

        The multiplier scales the predicted effectiveness (it is *not* a
        parameter change); period and multiplier are read from a single clock
        sample so they can never straddle an hour boundary.
        """
        from datetime import datetime as dt

        period = session_period(dt.now(UTC), ZoneInfo(profile.period_zone))
        if period == "morning":
            return "Morning", profile.morning_eff
        if period == "afternoon":
            return "Afternoon", profile.afternoon_eff
        return "Evening", profile.evening_eff

    def _suggest_alternatives(self, profile: AdaptiveProfile, current: str) -> list[str]:
        candidates = [p for p in _PROTOCOL_MODALITIES if p != current]
        scored = []
        for proto in candidates:
            mods = _PROTOCOL_MODALITIES[proto]
            avg = sum(profile.modality_effectiveness.get(m, 0.5) for m in mods) / max(1, len(mods))
            scored.append((proto, avg))
        scored.sort(key=lambda x: -x[1])
        return [p for p, _ in scored[:2]]
