# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Exercise catalogue and recommendations
"""Exercise catalogue and recommendations."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fluctara.therapy.models import EmotionalState, TherapeuticExercise, TherapyFramework

_EXERCISES: list[TherapeuticExercise] = [
    TherapeuticExercise(
        "cbt_thought_record",
        "Thought Record",
        "Identify and challenge automatic thoughts.",
        TherapyFramework.CBT,
        "cognitive",
        [
            "Write the situation",
            "Record automatic thought",
            "Identify emotions and intensity",
            "Find evidence for/against",
            "Write balanced thought",
            "Re-rate emotion",
        ],
        20,
    ),
    TherapeuticExercise(
        "cbt_behavioral_activation",
        "Behavioral Activation",
        "Schedule rewarding activities to break avoidance cycles.",
        TherapyFramework.CBT,
        "behavioral",
        [
            "List activities that used to bring pleasure",
            "Rate each for difficulty and mood boost",
            "Schedule smallest step this week",
            "Complete and record actual mood",
        ],
        15,
    ),
    TherapeuticExercise(
        "cbt_cognitive_restructuring",
        "Cognitive Restructuring",
        "Replace distorted thinking patterns with balanced ones.",
        TherapyFramework.CBT,
        "cognitive",
        [
            "Name the distortion",
            "Generate alternative perspective",
            "Test the alternative with evidence",
            "Adopt the most realistic view",
        ],
        20,
    ),
    TherapeuticExercise(
        "act_values_clarification",
        "Values Clarification",
        "Identify what matters most across life domains.",
        TherapyFramework.ACT,
        "acceptance",
        [
            "List ten life domains",
            "Rate current alignment 0-10",
            "Write two sentences on each valued direction",
            "Choose one committed action this week",
        ],
        30,
    ),
    TherapeuticExercise(
        "act_defusion",
        "Cognitive Defusion",
        "Create distance from unhelpful thoughts.",
        TherapyFramework.ACT,
        "acceptance",
        [
            "Notice the thought",
            "Say 'I notice I'm having the thought that…'",
            "Observe the thought like a passing cloud",
            "Return attention to the present",
        ],
        10,
    ),
    TherapeuticExercise(
        "dbt_wise_mind",
        "Wise Mind",
        "Access the intersection of emotion and reason.",
        TherapyFramework.DBT,
        "mindfulness",
        [
            "Sit comfortably and breathe",
            "Identify the emotional mind perspective",
            "Identify the rational mind perspective",
            "Ask: what would wise mind say?",
            "Trust the quiet knowing",
        ],
        10,
    ),
    TherapeuticExercise(
        "dbt_distress_tolerance",
        "TIPP Distress Tolerance",
        "Rapidly reduce emotional intensity.",
        TherapyFramework.DBT,
        "distress_tolerance",
        [
            "Temperature: cold water on face",
            "Intense exercise for 20 minutes",
            "Paced breathing: exhale longer than inhale",
            "Paired muscle relaxation",
        ],
        25,
    ),
    TherapeuticExercise(
        "mi_change_talk",
        "Eliciting Change Talk",
        "Explore personal motivations for change.",
        TherapyFramework.MI,
        "motivation",
        [
            "Ask: what concerns you about current behavior?",
            "Ask: how important is change on 0-10?",
            "Explore reasons above the midpoint",
            "Ask: what would change look like?",
        ],
        20,
    ),
    TherapeuticExercise(
        "mbct_body_scan",
        "Body Scan",
        "Non-judgmental attention to body sensations.",
        TherapyFramework.MBCT,
        "mindfulness",
        [
            "Lie down or sit comfortably",
            "Bring attention to feet",
            "Slowly move attention up the body",
            "Note sensations without judgment",
            "End with whole-body awareness",
        ],
        20,
    ),
    TherapeuticExercise(
        "sf_miracle_question",
        "Miracle Question",
        "Envision the preferred future to identify goals.",
        TherapyFramework.SOLUTION_FOCUSED,
        "goal_setting",
        [
            "Suppose a miracle happened tonight while you slept",
            "The problem is solved — what's different?",
            "What would you notice first?",
            "What small step moves toward that today?",
        ],
        15,
    ),
]


class InterventionRecommender:
    """Recommends therapeutic exercises for an emotional state within a framework."""

    def recommend(
        self,
        user_id: str,
        emotional_state: str,
        framework: str,
        context: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return up to four exercises of ``framework``; only regulation ones for a low state."""
        matches = [e for e in _EXERCISES if e.framework == framework]
        if emotional_state in (EmotionalState.VERY_LOW, EmotionalState.LOW):
            matches = [
                e
                for e in matches
                if e.category in ("distress_tolerance", "mindfulness", "behavioral")
            ]
        return [asdict(e) for e in matches[:4]]
