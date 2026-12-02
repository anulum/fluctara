# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Educational
"""Structured educational content: lessons, quizzes, progress tracking."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class Difficulty(StrEnum):
    """Label lessons by the background knowledge expected of the reader."""

    BEGINNER = "beginner"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"


class LessonCategory(StrEnum):
    """Group catalogue entries by their primary learning topic."""

    BRAINWAVES = "brainwaves"
    ENTRAINMENT = "entrainment"
    BIOMETRICS = "biometrics"
    PROTOCOLS = "protocols"
    SAFETY = "safety"
    SCIENCE = "science"


@dataclass
class Lesson:
    """Describe a catalogue entry and its learning requirements.

    The body contains the lesson text and duration_min is an estimate in
    minutes. Prerequisites identify other lessons by ID. Quiz questions
    are optional caller-readable dictionaries supplied with the lesson.
    """

    lesson_id: str
    title: str
    category: LessonCategory
    difficulty: Difficulty
    body: str
    duration_min: int = 5
    prerequisites: list[str] = field(default_factory=list)
    quiz_questions: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class LessonProgress:
    """Store one user's completion record for a lesson.

    Quiz score and completion time can be absent. The library records
    completion timestamps as ISO 8601 strings in UTC.
    """

    user_id: str
    lesson_id: str
    completed: bool = False
    quiz_score: float | None = None
    completed_at: str | None = None


BUILT_IN_LESSONS: list[Lesson] = [
    Lesson(
        "intro_brainwaves",
        "Understanding Brainwaves",
        LessonCategory.BRAINWAVES,
        Difficulty.BEGINNER,
        "Your brain produces electrical patterns called brainwaves. "
        "Five main bands: delta (sleep), theta (meditation), alpha (relaxation), "
        "beta (focus), gamma (cognition). Each has a frequency range measured in Hz.",
        duration_min=3,
    ),
    Lesson(
        "intro_entrainment",
        "What is Entrainment?",
        LessonCategory.ENTRAINMENT,
        Difficulty.BEGINNER,
        "Entrainment is the brain's tendency to synchronize with "
        "external rhythmic stimuli. Binaural beats present slightly different frequencies "
        "to each ear, creating a perceived beat at the difference frequency.",
        duration_min=4,
        prerequisites=["intro_brainwaves"],
    ),
    Lesson(
        "evs_explained",
        "EVS: How We Measure Effectiveness",
        LessonCategory.SCIENCE,
        Difficulty.INTERMEDIATE,
        "The Entrainment Verification Score (EVS) is a composite "
        "metric (0-100) combining relative band power increase, peak alignment, band "
        "dominance, and temporal consistency. Grades: A>=80%, B>=60%, C>=40%.",
        duration_min=5,
        prerequisites=["intro_entrainment"],
    ),
    Lesson(
        "safety_guide",
        "Safety and Contraindications",
        LessonCategory.SAFETY,
        Difficulty.BEGINNER,
        "Absolute contraindications: active seizure disorder, "
        "cardiac pacemaker. Relative: epilepsy (audio-only may be safe), psychiatric "
        "conditions (supervision recommended), pregnancy (limited data).",
        duration_min=3,
    ),
    Lesson(
        "iaf_personal",
        "Individual Alpha Frequency",
        LessonCategory.BIOMETRICS,
        Difficulty.ADVANCED,
        "Your Individual Alpha Frequency (IAF) is the peak frequency "
        "in the alpha band (8-12 Hz). Population mean is ~10 Hz. IAF declines ~0.015 Hz/year "
        "after age 20. Personalizing entrainment to your IAF improves effectiveness.",
        duration_min=5,
        prerequisites=["intro_brainwaves", "evs_explained"],
    ),
]


class LessonLibrary:
    """Structured lessons, quizzes and per-user progress tracking."""

    def __init__(self) -> None:
        """Index the bundled lessons and start with empty per-user progress."""
        self._lessons = {lesson.lesson_id: lesson for lesson in BUILT_IN_LESSONS}
        self._progress: dict[str, dict[str, LessonProgress]] = {}

    def list_lessons(
        self, category: str | None = None, difficulty: str | None = None
    ) -> list[Lesson]:
        """Return matching lessons in built-in catalogue order.

        A nonempty category or difficulty is matched exactly against the
        corresponding enum value. Both filters apply when supplied together.
        """
        lessons = list(self._lessons.values())
        if category:
            lessons = [ls for ls in lessons if ls.category == category]
        if difficulty:
            lessons = [ls for ls in lessons if ls.difficulty == difficulty]
        return lessons

    def get_lesson(self, lesson_id: str) -> Lesson | None:
        """Look up a lesson by ID and return None for an unknown ID."""
        return self._lessons.get(lesson_id)

    def complete_lesson(
        self, user_id: str, lesson_id: str, quiz_score: float | None = None
    ) -> LessonProgress:
        """Replace the user's completion record for the supplied lesson ID.

        The optional quiz score is stored as supplied. This writes a fresh
        UTC timestamp and accepts IDs independently of the lesson catalogue.
        """
        progress = LessonProgress(
            user_id=user_id,
            lesson_id=lesson_id,
            completed=True,
            quiz_score=quiz_score,
            completed_at=datetime.now(UTC).isoformat(),
        )
        self._progress.setdefault(user_id, {})[lesson_id] = progress
        return progress

    def erase_user(self, user_id: str) -> int:
        """Remove the account's lesson progress and return the number of records removed."""
        return len(self._progress.pop(user_id, {}))

    def get_progress(self, user_id: str) -> list[LessonProgress]:
        """Return the user's recorded progress in insertion order."""
        return list(self._progress.get(user_id, {}).values())

    def completion_pct(self, user_id: str) -> float:
        """Return recorded completions as a percentage of the catalogue.

        The result is rounded to one decimal place. An empty catalogue yields
        zero. The numerator counts all completed records for the user.
        """
        total = len(self._lessons)
        if total == 0:
            return 0.0
        completed = sum(1 for p in self._progress.get(user_id, {}).values() if p.completed)
        return round(completed / total * 100, 1)

    def next_lesson(self, user_id: str) -> Lesson | None:
        """Return the first incomplete lesson whose prerequisites are complete.

        The search uses catalogue order and returns None when the user has
        no remaining lesson whose prerequisite IDs are all completed.
        """
        completed_ids = {lid for lid, p in self._progress.get(user_id, {}).items() if p.completed}
        for lesson in self._lessons.values():
            if lesson.lesson_id in completed_ids:
                continue
            if all(pre in completed_ids for pre in lesson.prerequisites):
                return lesson
        return None
