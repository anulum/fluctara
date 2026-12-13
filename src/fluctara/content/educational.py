# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Educational
"""Structured educational content: lessons, quizzes, progress tracking."""

from __future__ import annotations

from collections.abc import Iterable
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from threading import Lock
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


@dataclass(frozen=True)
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

    def __init__(self, lessons: Iterable[Lesson] | None = None) -> None:
        """Index a private copy of the supplied curriculum or the bundled catalogue."""
        source = BUILT_IN_LESSONS if lessons is None else lessons
        self._lessons = {lesson.lesson_id: deepcopy(lesson) for lesson in source}
        self._requirements = tuple(
            (lesson, frozenset(lesson.prerequisites)) for lesson in self._lessons.values()
        )
        self._lock = Lock()
        self._progress: dict[str, dict[str, LessonProgress]] = {}

    @staticmethod
    def _copy(lesson: Lesson) -> Lesson:
        """Keep caller edits to prerequisites and nested quiz data out of the catalogue."""
        return Lesson(
            lesson.lesson_id,
            lesson.title,
            lesson.category,
            lesson.difficulty,
            lesson.body,
            lesson.duration_min,
            lesson.prerequisites.copy(),
            deepcopy(lesson.quiz_questions) if lesson.quiz_questions else [],
        )

    def list_lessons(
        self, category: str | None = None, difficulty: str | None = None
    ) -> list[Lesson]:
        """Return matching copies in catalogue order.

        A nonempty category or difficulty is matched exactly against the
        corresponding enum value. Both filters apply when supplied together.
        """
        return [
            self._copy(ls)
            for ls in self._lessons.values()
            if (not category or ls.category == category)
            and (not difficulty or ls.difficulty == difficulty)
        ]

    def get_lesson(self, lesson_id: str) -> Lesson | None:
        """Return an independent lesson or None for an unknown ID."""
        lesson = self._lessons.get(lesson_id)
        return self._copy(lesson) if lesson else None

    def complete_lesson(
        self, user_id: str, lesson_id: str, quiz_score: float | None = None
    ) -> LessonProgress:
        """Record the first completion time and the most recent explicit score.

        Unknown catalogue IDs raise KeyError. Scores must be fractions from zero
        through one. Retrying without a score preserves an existing grade.
        Prerequisites guide the next lesson without blocking independent study.
        """
        if lesson_id not in self._lessons:
            raise KeyError(lesson_id)
        if quiz_score is not None and (isinstance(quiz_score, bool) or not 0 <= quiz_score <= 1):
            raise ValueError("Quiz score must be between zero and one")
        with self._lock:
            records = self._progress.setdefault(user_id, {})
            record = records.get(lesson_id)
            if record is None:
                record = LessonProgress(
                    user_id, lesson_id, True, quiz_score, datetime.now(UTC).isoformat()
                )
            elif quiz_score is not None and quiz_score != record.quiz_score:
                record = replace(record, quiz_score=quiz_score)
            records[lesson_id] = record
            return record

    def erase_user(self, user_id: str) -> int:
        """Remove the account's lesson progress and return the number of records removed."""
        with self._lock:
            return len(self._progress.pop(user_id, {}))

    def get_progress(self, user_id: str) -> list[LessonProgress]:
        """Return immutable completion records in first-completion order."""
        with self._lock:
            return list(self._progress.get(user_id, {}).values())

    def _percentage(self, count: int) -> float:
        """Convert the number of distinct completed lessons into a percentage."""
        return round(count / len(self._lessons) * 100, 1) if self._lessons else 0.0

    def completion_pct(self, user_id: str) -> float:
        """Count each catalogue lesson once, returning zero for an empty curriculum."""
        with self._lock:
            return self._percentage(len(self._progress.get(user_id, {})))

    def progress_snapshot(self, user_id: str) -> tuple[list[LessonProgress], float]:
        """Derive both the records and their percentage from the same read."""
        records = self.get_progress(user_id)
        return records, self._percentage(len(records))

    def next_lesson(self, user_id: str) -> Lesson | None:
        """Return a copy of the first eligible incomplete lesson in catalogue order."""
        with self._lock:
            done = self._progress.get(user_id, {}).keys()
            for lesson, required in self._requirements:
                if lesson.lesson_id not in done and required <= done:
                    break
            else:
                return None
        return self._copy(lesson)
