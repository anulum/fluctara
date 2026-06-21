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

from fluctara.content.educational import EducationalEngine, Lesson, LessonProgress


class TestEducationalEngine:
    def test_list_all_lessons(self):
        assert len(EducationalEngine().list_lessons()) == 5

    def test_list_by_category(self):
        lessons = EducationalEngine().list_lessons(category="brainwaves")
        assert lessons
        assert all(ls.category == "brainwaves" for ls in lessons)

    def test_list_by_difficulty(self):
        lessons = EducationalEngine().list_lessons(difficulty="advanced")
        assert lessons
        assert all(ls.difficulty == "advanced" for ls in lessons)

    def test_list_by_category_and_difficulty(self):
        lessons = EducationalEngine().list_lessons(category="brainwaves", difficulty="beginner")
        assert all(ls.category == "brainwaves" and ls.difficulty == "beginner" for ls in lessons)

    def test_get_lesson_found_and_missing(self):
        eng = EducationalEngine()
        assert eng.get_lesson("intro_brainwaves") is not None
        assert eng.get_lesson("ghost") is None

    def test_complete_lesson_records_progress(self):
        progress = EducationalEngine().complete_lesson("u1", "intro_brainwaves", quiz_score=0.9)
        assert isinstance(progress, LessonProgress)
        assert progress.completed is True
        assert progress.quiz_score == 0.9
        assert progress.completed_at is not None

    def test_get_progress(self):
        eng = EducationalEngine()
        assert eng.get_progress("u1") == []
        eng.complete_lesson("u1", "intro_brainwaves")
        assert len(eng.get_progress("u1")) == 1

    def test_completion_pct_from_zero_to_full(self):
        eng = EducationalEngine()
        assert eng.completion_pct("u1") == 0.0
        eng.complete_lesson("u1", "intro_brainwaves")
        assert eng.completion_pct("u1") == 20.0
        for ls in eng.list_lessons():
            eng.complete_lesson("u1", ls.lesson_id)
        assert eng.completion_pct("u1") == 100.0

    def test_next_lesson_starts_with_no_prerequisite(self):
        assert EducationalEngine().next_lesson("u1").lesson_id == "intro_brainwaves"

    def test_next_lesson_advances_after_completion(self):
        eng = EducationalEngine()
        eng.complete_lesson("u1", "intro_brainwaves")
        nxt = eng.next_lesson("u1")
        assert nxt is not None
        assert nxt.lesson_id != "intro_brainwaves"

    def test_next_lesson_all_complete_returns_none(self):
        eng = EducationalEngine()
        for ls in eng.list_lessons():
            eng.complete_lesson("u1", ls.lesson_id)
        assert eng.next_lesson("u1") is None

    def test_next_lesson_skips_unmet_prerequisite(self):
        # A lesson whose prerequisite is never satisfied is skipped (defensive
        # branch: the built-in lessons are ordered so this never triggers).
        eng = EducationalEngine()
        locked = Lesson("locked", "Locked", "brainwaves", "beginner", "body", prerequisites=["x"])
        eng._lessons = {"locked": locked, **eng._lessons}
        assert eng.next_lesson("u1").lesson_id != "locked"

    def test_completion_pct_with_no_lessons(self):
        # Defensive zero-division guard when the lesson catalogue is empty.
        eng = EducationalEngine()
        eng._lessons = {}
        assert eng.completion_pct("u1") == 0.0


class TestEducationalPerformance:
    """Lesson listing and next-lesson selection run on the learning-panel path."""

    def test_list_and_next_budget(self):
        eng = EducationalEngine()
        eng.complete_lesson("u1", "intro_brainwaves")
        start = time.perf_counter()
        for _ in range(20_000):
            eng.list_lessons(category="brainwaves")
            eng.next_lesson("u1")
        elapsed = time.perf_counter() - start
        assert elapsed < 6.0, f"list+next too slow: {elapsed:.3f}s"
