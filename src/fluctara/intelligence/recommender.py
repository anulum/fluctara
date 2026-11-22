# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Recommender
"""Protocol recommendation engine based on session history."""

from __future__ import annotations

from typing import Any

from fluctara.clinical.outcomes import SessionOutcome

DEFAULT_PROTOCOL = "instant_calm"

PROGRESSIVE_PROTOCOLS: list[dict[str, Any]] = [
    {"protocol_id": "deep_focus", "reason": "Strong EVS", "confidence": 0.8},
    {"protocol_id": "gamma_boost", "reason": "Advance to gamma", "confidence": 0.7},
]

EASIER_PROTOCOLS: list[dict[str, Any]] = [
    {"protocol_id": "gentle_relax", "reason": "Lower difficulty", "confidence": 0.8},
    {"protocol_id": "instant_calm", "reason": "Baseline recovery", "confidence": 0.7},
]

COHERENCE_PROTOCOLS: list[dict[str, Any]] = [
    {"protocol_id": "hrv_coherence", "reason": "HRV improving", "confidence": 0.75},
]


class ProtocolRecommender:
    """Rule-based protocol recommendations from a user's recent session outcomes."""

    def recommend(
        self,
        recent_outcomes: list[SessionOutcome],
        user_preferences: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Recommend protocols from the outcomes, newest first; ``user_preferences`` is not read.

        Three good grades of the last five advance, three poor ones ease off, a rising RMSSD
        adds coherence; protocols used in the last three sessions are left out.
        """
        if not recent_outcomes:
            return [
                {
                    "protocol_id": DEFAULT_PROTOCOL,
                    "reason": "First session default",
                    "confidence": 0.9,
                }
            ]

        grades = [o.evs_grade for o in recent_outcomes[:5]]
        good_grades = sum(1 for g in grades if g in ("A", "B"))
        poor_grades = sum(1 for g in grades if g in ("D", "F"))

        recently_used = {o.protocol_id for o in recent_outcomes[:3]}

        hrv_improving = self._check_hrv_trend(recent_outcomes)

        recommendations = []

        if good_grades >= 3:
            for p in PROGRESSIVE_PROTOCOLS:
                if p["protocol_id"] not in recently_used:
                    recommendations.append(dict(p))
        elif poor_grades >= 3:
            for p in EASIER_PROTOCOLS:
                if p["protocol_id"] not in recently_used:
                    recommendations.append(dict(p))

        if hrv_improving:
            for p in COHERENCE_PROTOCOLS:
                if p["protocol_id"] not in recently_used:
                    recommendations.append(dict(p))

        if not recommendations:
            recommendations.append(
                {
                    "protocol_id": DEFAULT_PROTOCOL,
                    "reason": "Maintain current progress",
                    "confidence": 0.6,
                }
            )

        return recommendations

    def session_insights(self, outcome: SessionOutcome) -> dict[str, Any]:
        """Return one session's strengths, improvements and next steps by fixed rules."""
        strengths = []
        improvements = []
        next_steps = []

        if outcome.evs_grade in ("A", "B"):
            strengths.append(f"Strong entrainment (grade {outcome.evs_grade})")
        elif outcome.evs_grade in ("D", "F"):
            improvements.append("Entrainment below target")

        if outcome.evs_peak > 70:
            strengths.append(f"Peak EVS reached {outcome.evs_peak:.0f}")

        if outcome.duration_s >= 1200:
            strengths.append("Sustained 20+ minute session")
        elif outcome.duration_s < 300:
            improvements.append("Session under 5 minutes")

        if outcome.adaptation_count > 5:
            improvements.append("High adaptation count")

        if outcome.evs_grade in ("A", "B"):
            next_steps.append("Try a more advanced protocol")
        else:
            next_steps.append("Repeat with reduced distractions")

        return {
            "strengths": strengths,
            "improvements": improvements,
            "next_steps": next_steps,
        }

    @staticmethod
    def _check_hrv_trend(outcomes: list[SessionOutcome]) -> bool:
        rmssd_values = []
        for o in outcomes[:5]:
            if o.hrv_metrics and "rmssd" in o.hrv_metrics:
                rmssd_values.append(o.hrv_metrics["rmssd"])
        if len(rmssd_values) < 2:
            return False
        return bool(rmssd_values[0] > rmssd_values[-1])
