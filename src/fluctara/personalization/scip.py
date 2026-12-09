# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Scip
"""SCIP — Self-Consistent Individualized Protocol engine.

Adaptive protocol selection from session history, sensitivity profiling,
and multi-session learning curves. Extends the base ResonanceProfileBuilder
with data-driven protocol sequencing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class SessionOutcome:
    """One session's result: its EVS average and peak, its length, and the user's rating."""

    session_id: str
    protocol_id: str
    evs_avg: float
    evs_peak: float
    duration_min: float
    user_rating: float = 0.0
    timestamp: str = ""


@dataclass
class SensitivityProfile:
    """Per-user responsiveness model built from session history."""

    user_id: str
    best_protocol: str | None = None
    best_evs: float = 0.0
    avg_evs: float = 0.0
    sessions_analyzed: int = 0
    protocol_scores: dict[str, float] = field(default_factory=dict)
    optimal_duration_min: float = 30.0
    optimal_time_of_day: str | None = None
    sensitivity_score: float = 0.5


@dataclass
class ProtocolRecommendation:
    """A recommended protocol with its predicted EVS, confidence and runners-up."""

    protocol_id: str
    predicted_evs: float
    confidence: float
    rationale: str
    alternatives: list[str] = field(default_factory=list)


class SCIPRecommender:
    """Adaptive protocol selection from session history."""

    def __init__(self) -> None:
        """Start with no session history and no profiles."""
        self._history: dict[str, list[SessionOutcome]] = {}
        self._profiles: dict[str, SensitivityProfile] = {}

    def record_outcome(self, user_id: str, outcome: SessionOutcome) -> None:
        """Append a session outcome to the user's history and refresh their profile."""
        self._history.setdefault(user_id, []).append(outcome)
        self._update_profile(user_id)

    def get_profile(self, user_id: str) -> SensitivityProfile:
        """Return the user's sensitivity profile, creating an empty one on first use."""
        if user_id not in self._profiles:
            self._profiles[user_id] = SensitivityProfile(user_id=user_id)
        return self._profiles[user_id]

    def recommend(
        self,
        user_id: str,
        intent: str = "relaxation",
        available_protocols: list[str] | None = None,
    ) -> ProtocolRecommendation:
        """Recommend the protocol with the best recency-weighted EVS average.

        Each session weighs 0.1 more than the one before it. When ``available_protocols`` is given,
        only those are considered; with no usable history the intent's default applies. Confidence
        grows with the number of sessions and reaches 1 at 20. Up to three runners-up are returned
        as alternatives.
        """
        self.get_profile(user_id)
        history = self._history.get(user_id, [])

        if not history:
            return self._default_recommendation(intent, available_protocols)

        # Score each protocol by weighted EVS average (recent sessions weighted more)
        protocol_evs: dict[str, list[tuple[float, float]]] = {}
        for i, outcome in enumerate(history):
            weight = 1.0 + i * 0.1  # recency bias
            protocol_evs.setdefault(outcome.protocol_id, []).append((outcome.evs_avg, weight))

        scored: list[tuple[str, float]] = []
        for pid, entries in protocol_evs.items():
            if available_protocols and pid not in available_protocols:
                continue
            total_w = sum(w for _, w in entries)
            weighted_avg = sum(v * w for v, w in entries) / total_w if total_w > 0 else 0.0
            scored.append((pid, weighted_avg))

        scored.sort(key=lambda x: x[1], reverse=True)

        if not scored:
            return self._default_recommendation(intent, available_protocols)

        best_pid, best_evs = scored[0]
        alternatives = [pid for pid, _ in scored[1:4]]
        confidence = min(1.0, len(history) / 20.0)

        return ProtocolRecommendation(
            protocol_id=best_pid,
            predicted_evs=round(best_evs, 1),
            confidence=round(confidence, 2),
            rationale=f"Best weighted EVS ({best_evs:.1f}) from {len(history)} sessions",
            alternatives=alternatives,
        )

    def get_learning_curve(self, user_id: str) -> list[dict[str, Any]]:
        """Return each session's EVS average with the running mean, in session order."""
        history = self._history.get(user_id, [])
        curve = []
        running_sum = 0.0
        for i, outcome in enumerate(history):
            running_sum += outcome.evs_avg
            curve.append(
                {
                    "session": i + 1,
                    "evs_avg": round(outcome.evs_avg, 1),
                    "running_avg": round(running_sum / (i + 1), 1),
                    "protocol_id": outcome.protocol_id,
                }
            )
        return curve

    def suggest_next_protocol(
        self, user_id: str, explored_protocols: list[str] | None = None
    ) -> str:
        """Balance exploitation (best protocol) vs exploration (untried protocols)."""
        profile = self.get_profile(user_id)
        explored = set(explored_protocols or profile.protocol_scores.keys())

        # Default protocol pool
        all_protocols = [
            "deep_sleep",
            "deep_focus",
            "zen_meditation",
            "instant_calm",
            "morning_energy",
            "creative_flow",
        ]

        unexplored = [p for p in all_protocols if p not in explored]
        if unexplored and profile.sessions_analyzed < 10:
            return unexplored[0]

        if profile.best_protocol:
            return profile.best_protocol

        return "instant_calm"

    def _update_profile(self, user_id: str) -> None:
        history = self._history.get(user_id, [])
        if not history:
            return

        profile = self.get_profile(user_id)
        profile.sessions_analyzed = len(history)

        total_evs = sum(o.evs_avg for o in history)
        profile.avg_evs = round(total_evs / len(history), 1)

        # Per-protocol averages
        proto_totals: dict[str, list[float]] = {}
        for o in history:
            proto_totals.setdefault(o.protocol_id, []).append(o.evs_avg)
        profile.protocol_scores = {
            pid: round(sum(vals) / len(vals), 1) for pid, vals in proto_totals.items()
        }

        best = max(profile.protocol_scores, key=lambda k: profile.protocol_scores[k])
        profile.best_protocol = best
        profile.best_evs = profile.protocol_scores[best]

        # Optimal duration: weighted average of top-performing sessions
        top_sessions = sorted(history, key=lambda o: o.evs_avg, reverse=True)[:5]
        profile.optimal_duration_min = round(
            sum(o.duration_min for o in top_sessions) / len(top_sessions), 0
        )

        # Sensitivity: std deviation of EVS scores (higher variance = more sensitive)
        if len(history) >= 3:
            mean = profile.avg_evs
            variance = sum((o.evs_avg - mean) ** 2 for o in history) / len(history)
            profile.sensitivity_score = round(min(1.0, variance**0.5 / 30.0), 2)

    def _default_recommendation(
        self, intent: str, available: list[str] | None
    ) -> ProtocolRecommendation:
        intent_map = {
            "relaxation": "instant_calm",
            "focus": "deep_focus",
            "sleep": "deep_sleep",
            "meditation": "zen_meditation",
            "creativity": "creative_flow",
            "energy": "morning_energy",
        }
        pid = intent_map.get(intent, "instant_calm")
        if available and pid not in available:
            pid = available[0]
        return ProtocolRecommendation(
            protocol_id=pid,
            predicted_evs=0.0,
            confidence=0.0,
            rationale="No session history — using default for intent",
        )
