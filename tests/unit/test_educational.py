# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Educational
"""Tests for the in-app educational lesson engine.

Covers listing the built-in lessons with category and difficulty filters,
lesson lookup with the not-found return, completion recording with quiz
score and timestamp, per-user progress retrieval, the completion percentage
from zero through full, the prerequisite-aware next-lesson selection across
the empty, mid-progress and all-complete states, and a list/next timing
budget. The engine is pure in-memory state with no Rust path.
"""

from __future__ import annotations

import time

import pytest

from fluctara.content.educational import (
    Difficulty,
    Lesson,
    LessonCategory,
    LessonLibrary,
    LessonProgress,
)
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget


class TestLessonLibrary:
    """Exercise a complete curriculum from the public learner interface."""

    def test_list_all_lessons(self) -> None:
        """The bundled curriculum has five distinct lessons."""
        assert len(LessonLibrary().list_lessons()) == 5

    def test_list_by_category(self) -> None:
        """Select only lessons in the requested topic."""
        lessons = LessonLibrary().list_lessons(category="brainwaves")
        assert lessons
        assert all(ls.category == "brainwaves" for ls in lessons)

    def test_list_by_difficulty(self) -> None:
        """Select only the requested difficulty."""
        lessons = LessonLibrary().list_lessons(difficulty="advanced")
        assert lessons
        assert all(ls.difficulty == "advanced" for ls in lessons)

    def test_list_by_category_and_difficulty(self) -> None:
        """Intersect topic and level filters."""
        lessons = LessonLibrary().list_lessons(category="brainwaves", difficulty="beginner")
        assert lessons
        assert all(ls.category == "brainwaves" and ls.difficulty == "beginner" for ls in lessons)

    def test_get_lesson_found_and_missing(self) -> None:
        """Distinguish known lesson identifiers from unknown ones."""
        eng = LessonLibrary()
        assert eng.get_lesson("intro_brainwaves") is not None
        assert eng.get_lesson("ghost") is None

    def test_complete_lesson_records_progress(self) -> None:
        """Record a fractional quiz score and completion time."""
        progress = LessonLibrary().complete_lesson("u1", "intro_brainwaves", quiz_score=0.9)
        assert isinstance(progress, LessonProgress)
        assert progress.completed is True
        assert progress.quiz_score == 0.9
        assert progress.completed_at is not None

    def test_get_progress(self) -> None:
        """Separate a fresh learner from their first recorded completion."""
        eng = LessonLibrary()
        assert eng.get_progress("u1") == []
        eng.complete_lesson("u1", "intro_brainwaves")
        assert len(eng.get_progress("u1")) == 1

    def test_completion_pct_from_zero_to_full(self) -> None:
        """Reach full progress exactly once even with repeated completions."""
        eng = LessonLibrary()
        assert eng.completion_pct("u1") == 0.0
        eng.complete_lesson("u1", "intro_brainwaves")
        assert eng.completion_pct("u1") == 20.0
        for ls in eng.list_lessons():
            eng.complete_lesson("u1", ls.lesson_id)
        assert eng.completion_pct("u1") == 100.0

    def test_next_lesson_starts_with_no_prerequisite(self) -> None:
        """Offer an introductory lesson before dependent material."""
        assert must(LessonLibrary().next_lesson("u1")).lesson_id == "intro_brainwaves"

    def test_next_lesson_advances_after_completion(self) -> None:
        """Advance past the first completed lesson."""
        eng = LessonLibrary()
        eng.complete_lesson("u1", "intro_brainwaves")
        nxt = eng.next_lesson("u1")
        assert nxt is not None
        assert nxt.lesson_id != "intro_brainwaves"

    def test_next_lesson_all_complete_returns_none(self) -> None:
        """Stop recommending lessons after the catalogue is complete."""
        eng = LessonLibrary()
        for ls in eng.list_lessons():
            eng.complete_lesson("u1", ls.lesson_id)
        assert eng.next_lesson("u1") is None

    def test_next_lesson_skips_unmet_prerequisite(self) -> None:
        """Skip a lesson whose prerequisite is absent."""
        # A lesson whose prerequisite is never satisfied is skipped (defensive
        # branch: the built-in lessons are ordered so this never triggers).
        locked = Lesson(
            "locked",
            "Locked",
            LessonCategory("brainwaves"),
            Difficulty("beginner"),
            "body",
            prerequisites=["x"],
        )
        eng = LessonLibrary([locked, *LessonLibrary().list_lessons()])
        assert must(eng.next_lesson("u1")).lesson_id != "locked"

    def test_completion_pct_with_no_lessons(self) -> None:
        """Handle an empty course without dividing by zero."""
        # Defensive zero-division guard when the lesson catalogue is empty.
        eng = LessonLibrary([])
        assert eng.completion_pct("u1") == 0.0

    @pytest.mark.parametrize("score", [True, -0.1, 1.1, float("nan"), float("inf")])
    def test_invalid_quiz_is_not_recorded(self, score: float) -> None:
        """Keep the original result after an invalid service-level update."""
        eng = LessonLibrary()
        first = eng.complete_lesson("u", "safety_guide", 0.25)
        with pytest.raises(ValueError):
            eng.complete_lesson("u", "safety_guide", score)
        assert eng.progress_snapshot("u") == ([first], 20.0)

    def test_catalogue_edits_cannot_change_recommendations(self) -> None:
        """Separate authoring inputs and returned quiz content from the live course."""
        start, follow = LessonLibrary().list_lessons()[:2]
        start.quiz_questions.append({"answers": ["alpha", "beta"]})
        eng = LessonLibrary([follow, start])
        follow.prerequisites.clear()
        start.quiz_questions.clear()
        lesson = must(eng.next_lesson("u"))
        assert lesson.lesson_id == "intro_brainwaves"
        lesson.quiz_questions[0]["answers"].clear()
        eng.list_lessons()[0].prerequisites.clear()
        assert must(eng.get_lesson("intro_brainwaves")).quiz_questions == [
            {"answers": ["alpha", "beta"]}
        ]
        assert must(eng.next_lesson("u")).lesson_id == "intro_brainwaves"
        with pytest.raises(KeyError):
            eng.complete_lesson("u", "safety_guide")
        assert eng.progress_snapshot("u") == ([], 0.0)

    def test_erasure_and_rescoring_keep_old_snapshots_consistent(self) -> None:
        """A regrade cannot rewrite an earlier read, even across erasure."""
        eng = LessonLibrary()
        first = eng.complete_lesson("u", "safety_guide", 0)
        old = eng.progress_snapshot("u")
        assert eng.complete_lesson("u", "safety_guide", 0) == first
        current = eng.complete_lesson("u", "safety_guide", 1)
        assert eng.erase_user("u") == 1
        assert eng.progress_snapshot("u") == ([], 0.0)
        assert old == ([first], 20.0)
        assert first.quiz_score == 0 and current.quiz_score == 1


class TestEducationalPerformance:
    """Lesson listing and next-lesson selection run on the learning-panel path."""

    def test_list_and_next_budget(self) -> None:
        """Keep the existing budget for 20,000 filtered lists and recommendations."""
        eng = LessonLibrary()
        eng.complete_lesson("u1", "intro_brainwaves")
        start = time.perf_counter()
        for _ in range(20_000):
            eng.list_lessons(category="brainwaves")
            eng.next_lesson("u1")
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"list+next too slow: {elapsed:.3f}s"
