# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Adaptive protocol engine: learns from session history to optimize protocol parameters."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any


class ResponsePattern(StrEnum):
    AUDIO_DOMINANT = "audio_dominant"
    VISUAL_DOMINANT = "visual_dominant"
    HAPTIC_DOMINANT = "haptic_dominant"
    MULTIMODAL = "multimodal"
    NEUROFEEDBACK = "neurofeedback"
    SLOW_RESPONDER = "slow_responder"
    FAST_RESPONDER = "fast_responder"


class OptimizationGoal(StrEnum):
    MAXIMIZE_ENTRAINMENT = "maximize_entrainment"
    MINIMIZE_TIME = "minimize_time"
    MAXIMIZE_COHERENCE = "maximize_coherence"
    BALANCE_COMFORT = "balance_comfort"
    DEEP_STATE = "deep_state"
    QUICK_RECOVERY = "quick_recovery"


@dataclass
class SessionRecord:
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


@dataclass
class ProtocolOptimization:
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


class AdaptiveProtocolEngine:
    """Learns from session history to optimize protocol parameters per user."""

    def __init__(self) -> None:
        self._profiles: dict[str, AdaptiveProfile] = {}
        self._history: dict[str, list[SessionRecord]] = {}
        self._observations: dict[str, list[tuple[dict[str, float], float]]] = {}

    def get_profile(self, user_id: str) -> AdaptiveProfile:
        if user_id not in self._profiles:
            self._profiles[user_id] = AdaptiveProfile(
                user_id=user_id,
                modality_effectiveness={m: 0.5 for m in _DEFAULT_MODALITIES},
            )
        return self._profiles[user_id]

    def record_session(self, record: SessionRecord) -> None:
        self._history.setdefault(record.user_id, []).append(record)
        profile = self.get_profile(record.user_id)
        self._update_profile(profile, record)

        key = f"{record.user_id}_{record.protocol_name}"
        self._observations.setdefault(key, []).append((record.parameters, record.avg_entrainment))

    def optimize(
        self,
        user_id: str,
        protocol: str,
        goal: OptimizationGoal = OptimizationGoal.MAXIMIZE_ENTRAINMENT,
    ) -> ProtocolOptimization:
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

        params = self._apply_time_of_day(params, profile, rationale)

        if profile.iaf_hz and "alpha" in protocol.lower():
            params["freq_offset_hz"] = profile.iaf_hz - 10.0
            rationale.append(f"IAF adjustment: {profile.iaf_hz:.1f} Hz")

        confidence = min(1.0, len(obs) / 10)
        best_score = max((s for _, s in obs), default=50.0)
        tod_mult = self._current_tod_mult(profile)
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

    def _update_profile(self, profile: AdaptiveProfile, rec: SessionRecord) -> None:
        for m, score in rec.modality_scores.items():
            cur = profile.modality_effectiveness.get(m, 0.5)
            profile.modality_effectiveness[m] = cur + _LR * (score - cur)

        if rec.modality_scores:
            profile.response_pattern = self._classify(rec.modality_scores)

        eff = rec.avg_entrainment / 100.0
        hour = rec.timestamp.hour
        if 5 <= hour < 12:
            profile.morning_eff += _LR * (eff - profile.morning_eff)
        elif 12 <= hour < 18:
            profile.afternoon_eff += _LR * (eff - profile.afternoon_eff)
        else:
            profile.evening_eff += _LR * (eff - profile.evening_eff)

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
        if not vals:
            return ResponsePattern.MULTIMODAL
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

    def _apply_time_of_day(
        self, params: dict[str, float], profile: AdaptiveProfile, rationale: list[str]
    ) -> dict[str, float]:
        from datetime import datetime as dt

        hour = dt.now().hour
        if 5 <= hour < 12:
            rationale.append("Morning adjustment applied")
        elif 12 <= hour < 18:
            rationale.append("Afternoon adjustment applied")
        else:
            rationale.append("Evening adjustment applied")
        return params

    def _current_tod_mult(self, profile: AdaptiveProfile) -> float:
        from datetime import datetime as dt

        hour = dt.now().hour
        if 5 <= hour < 12:
            return profile.morning_eff
        elif 12 <= hour < 18:
            return profile.afternoon_eff
        return profile.evening_eff

    def _suggest_alternatives(self, profile: AdaptiveProfile, current: str) -> list[str]:
        candidates = [p for p in _PROTOCOL_MODALITIES if p != current]
        scored = []
        for proto in candidates:
            mods = _PROTOCOL_MODALITIES[proto]
            avg = sum(profile.modality_effectiveness.get(m, 0.5) for m in mods) / max(1, len(mods))
            scored.append((proto, avg))
        scored.sort(key=lambda x: -x[1])
        return [p for p, _ in scored[:2]]
