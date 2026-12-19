# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Templates for guided exercises and reflection
"""Templates for guided exercises and reflection."""

from __future__ import annotations

from typing import Any


class ContentGenerator:
    """Template affirmations, journaling prompts, meditation scripts and reframe prompts."""

    _AFFIRMATIONS: dict[str, list[str]] = {
        "self_worth": [
            "I am enough exactly as I am.",
            "My value is not determined by my productivity.",
            "I deserve care and compassion.",
        ],
        "resilience": [
            "I have survived difficult things before.",
            "Each challenge builds my strength.",
            "I am capable of growth.",
        ],
        "calm": [
            "I can find stillness within uncertainty.",
            "My breath is always available as an anchor.",
            "I choose to return to the present.",
        ],
    }
    _JOURNAL_PROMPTS: dict[str, list[str]] = {
        "gratitude": [
            "List three small things that went well today.",
            "Who helped you this week and how?",
            "What does your body allow you to do that you appreciate?",
        ],
        "self_compassion": [
            "How would you speak to a close friend in your situation?",
            "What does your inner critic say, and what does wise self reply?",
        ],
        "values": [
            "What matters most to you right now and why?",
            "When did you last act in line with your deepest values?",
        ],
    }

    def generate_affirmation(self, category: str, context: str | None = None) -> dict[str, str]:
        """Return a random affirmation of ``category`` (self-worth when unknown)."""
        pool = self._AFFIRMATIONS.get(category, self._AFFIRMATIONS["self_worth"])
        import random

        return {"category": category, "affirmation": random.choice(pool)}

    def generate_journaling_prompt(self, category: str) -> dict[str, str]:
        """Return a random journaling prompt of ``category`` (gratitude when unknown)."""
        pool = self._JOURNAL_PROMPTS.get(category, self._JOURNAL_PROMPTS["gratitude"])
        import random

        return {"category": category, "prompt": random.choice(pool)}

    def generate_meditation_script(self, theme: str, duration: int) -> dict[str, Any]:
        """Return the script of ``theme`` (breath when unknown) for ``duration`` minutes."""
        scripts = {
            "breath": (
                f"Settle into a comfortable position. For the next"
                f" {duration} minutes, bring your attention to the"
                " natural rhythm of your breath. Notice the"
                " inhale\u2026 pause\u2026 exhale. When your mind"
                " wanders \u2014 and it will \u2014 gently return"
                " without judgment."
            ),
            "body_scan": (
                f"Over the next {duration} minutes, slowly move"
                " your awareness through your body from feet to"
                " crown. Notice sensation without needing to"
                " change anything. Simply observe."
            ),
            "loving_kindness": (
                f"For {duration} minutes, silently repeat: 'May I"
                " be safe. May I be healthy. May I be at ease.'"
                " Then extend the same wish to someone you love,"
                " then to all beings."
            ),
        }
        return {
            "theme": theme,
            "duration_minutes": duration,
            "script": scripts.get(theme, scripts["breath"]),
        }

    def generate_cognitive_reframe(self, thought: str, distortions: list[str]) -> dict[str, Any]:
        """Return reframe prompts for the named distortions, or a general prompt."""
        reframes = {
            "all_or_nothing": "Consider what a middle-ground version of this situation looks like.",
            "catastrophizing": "What is the realistic most likely outcome, not the worst case?",
            "mind_reading": "What evidence do you actually have for what they think?",
            "should_statements": (
                "What would a flexible, self-compassionate preference look like instead?"
            ),
            "emotional_reasoning": "What would you think if you weren't feeling this way?",
            "personalization": "What other factors contributed to this outcome?",
        }
        suggestions = [reframes[d] for d in distortions if d in reframes]
        return {
            "original_thought": thought,
            "distortions": distortions,
            "reframe_prompts": suggestions
            or ["What is an alternative, more balanced way to view this?"],
        }
