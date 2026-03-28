# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Template-based content generation: session descriptions, tips, narratives."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

_PROTOCOL_DESCRIPTIONS: dict[str, str] = {
    "deep_sleep": "Delta-wave entrainment guiding you into restorative slow-wave sleep.",
    "deep_focus": "Beta-frequency entrainment for sustained attention and mental clarity.",
    "zen_meditation": "Theta-alpha crossover promoting deep meditative awareness.",
    "instant_calm": "Alpha-wave protocol for rapid stress reduction and nervous system reset.",
    "morning_energy": "Beta entrainment with energizing carrier frequencies for morning alertness.",
    "creative_flow": "Theta-dominant protocol activating divergent thinking pathways.",
}

_INTENT_TIPS: dict[str, list[str]] = {
    "sleep": [
        "Dim lights 30 minutes before your session",
        "Avoid screens after your session ends",
        "Keep your room cool (18-20°C) for optimal sleep",
    ],
    "focus": [
        "Clear your workspace before starting",
        "Use noise-cancelling headphones for best results",
        "Take a 5-minute break every 25 minutes after the session",
    ],
    "relaxation": [
        "Find a comfortable seated or lying position",
        "Close your eyes and let the audio guide you",
        "Practice slow, deep breathing during the session",
    ],
    "meditation": [
        "Set an intention before starting",
        "Don't judge wandering thoughts — gently return to the audio",
        "Consistency matters more than duration",
    ],
}


@dataclass
class GeneratedContent:
    content_type: str
    text: str
    context: dict[str, Any] | None = None


class ContentGenerator:
    """Generates session descriptions, tips, and progress narratives."""

    def describe_protocol(self, protocol_id: str) -> GeneratedContent:
        text = _PROTOCOL_DESCRIPTIONS.get(protocol_id, f"Entrainment protocol: {protocol_id}")
        return GeneratedContent("protocol_description", text, {"protocol_id": protocol_id})

    def tips_for_intent(self, intent: str) -> GeneratedContent:
        tips = _INTENT_TIPS.get(intent, ["Relax and let the entrainment guide your brainwaves"])
        text = "\n".join(f"- {tip}" for tip in tips)
        return GeneratedContent("tips", text, {"intent": intent})

    def progress_narrative(
        self,
        total_sessions: int,
        avg_evs: float,
        best_grade: str,
        trend: str = "stable",
    ) -> GeneratedContent:
        parts = [f"You've completed {total_sessions} session{'s' if total_sessions != 1 else ''}."]

        if avg_evs >= 70:
            parts.append(f"Your average EVS of {avg_evs:.0f} shows strong entrainment response.")
        elif avg_evs >= 50:
            parts.append(f"Your average EVS of {avg_evs:.0f} indicates moderate engagement.")
        else:
            parts.append(f"Your average EVS of {avg_evs:.0f} suggests room for improvement.")

        if trend == "improving":
            parts.append("Your scores are trending upward — keep it up.")
        elif trend == "declining":
            parts.append(
                "Recent scores have dipped. Consider adjusting your protocol or environment."
            )

        if best_grade in ("A", "B"):
            parts.append(f"Best grade achieved: {best_grade}.")

        return GeneratedContent(
            "progress_narrative",
            " ".join(parts),
            {"sessions": total_sessions, "avg_evs": avg_evs, "trend": trend},
        )
