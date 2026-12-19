# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Word lists and emotional cues in a message
"""Word lists and emotional cues in a message."""

from __future__ import annotations

from typing import Any

from fluctara.wellness.crisis_support import mentions_self_harm
from fluctara.wellness.distortion_cues import possible_distortions

_POSITIVE_WORDS = frozenset(
    {
        "happy",
        "joy",
        "great",
        "wonderful",
        "love",
        "calm",
        "peaceful",
        "content",
        "grateful",
        "hopeful",
        "excited",
        "confident",
        "proud",
    }
)
_NEGATIVE_WORDS = frozenset(
    {
        "sad",
        "depressed",
        "hopeless",
        "worthless",
        "hate",
        "terrible",
        "awful",
        "miserable",
        "broken",
        "empty",
        "lost",
        "fail",
    }
)
_STRESS_WORDS = frozenset(
    {
        "overwhelmed",
        "stressed",
        "pressure",
        "deadline",
        "burden",
        "exhausted",
        "drained",
        "tense",
        "anxious",
        "nervous",
        "worried",
    }
)


class EmotionalAnalyzer:
    """Word-list analysis of a message: valence, arousal, tone, distortion cues, self-harm."""

    def analyze_text(self, text: str) -> dict[str, Any]:
        """Return the word-list analysis of ``text``; ``crisis_indicated`` is the self-harm rule."""
        lower = text.lower()
        words = set(lower.split())

        pos = len(words & _POSITIVE_WORDS)
        neg = len(words & _NEGATIVE_WORDS)
        stress = len(words & _STRESS_WORDS)
        crisis = mentions_self_harm(text)

        valence = (pos - neg) / max(pos + neg, 1) if (pos + neg) > 0 else 0.0
        arousal = min((stress + neg) / max(len(words), 1) * 10, 1.0)

        if crisis:
            dominant = "crisis"
        elif neg > pos:
            dominant = "negative"
        elif stress > 0:
            dominant = "stressed"
        elif pos > neg:
            dominant = "positive"
        else:
            dominant = "neutral"

        distortions = possible_distortions(text)

        return {
            "valence": round(valence, 3),
            "arousal": round(arousal, 3),
            "dominant_emotion": dominant,
            "distortions": distortions,
            "crisis_indicated": crisis,
        }
