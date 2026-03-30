# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Education
"""REST endpoints for educational content: courses, lessons, progress."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from fluctara.content.educational import EducationalEngine

router = APIRouter(prefix="/api/v1/education", tags=["education"])

_engine: EducationalEngine | None = None


def _get_engine() -> EducationalEngine:
    global _engine
    if _engine is None:
        _engine = EducationalEngine()
    return _engine


class CompleteLessonRequest(BaseModel):
    user_id: str = "default"
    quiz_score: float | None = None


@router.get("/courses")
def list_courses() -> Any:
    """List all lesson categories as 'courses'."""
    engine = _get_engine()
    lessons = engine.list_lessons()
    categories: dict[str, list[dict[str, Any]]] = {}
    for lesson in lessons:
        cat = lesson.category.value
        categories.setdefault(cat, []).append(
            {
                "lesson_id": lesson.lesson_id,
                "title": lesson.title,
                "difficulty": lesson.difficulty.value,
                "duration_min": lesson.duration_min,
            }
        )
    return [
        {"course_id": cat, "name": cat.replace("_", " ").title(), "lessons": ls}
        for cat, ls in categories.items()
    ]


@router.get("/courses/{course_id}")
def get_course(course_id: str) -> Any:
    """Get lessons for a specific category/course."""
    engine = _get_engine()
    lessons = engine.list_lessons(category=course_id)
    if not lessons:
        raise HTTPException(404, f"Course not found: {course_id}")
    return {
        "course_id": course_id,
        "name": course_id.replace("_", " ").title(),
        "lessons": [asdict(ls) for ls in lessons],
    }


@router.get("/courses/{course_id}/lessons")
def list_lessons(course_id: str) -> Any:
    """List lessons for a course."""
    engine = _get_engine()
    lessons = engine.list_lessons(category=course_id)
    return [asdict(ls) for ls in lessons]


@router.get("/lessons/{lesson_id}")
def get_lesson(lesson_id: str) -> Any:
    """Get a single lesson by ID."""
    engine = _get_engine()
    lesson = engine.get_lesson(lesson_id)
    if not lesson:
        raise HTTPException(404, f"Lesson not found: {lesson_id}")
    return asdict(lesson)


@router.post("/lessons/{lesson_id}/complete")
def complete_lesson(lesson_id: str, req: CompleteLessonRequest) -> Any:
    """Mark a lesson as completed."""
    engine = _get_engine()
    if not engine.get_lesson(lesson_id):
        raise HTTPException(404, f"Lesson not found: {lesson_id}")
    progress = engine.complete_lesson(req.user_id, lesson_id, req.quiz_score)
    return asdict(progress)


@router.get("/progress/{user_id}")
def get_progress(user_id: str) -> Any:
    """Get user's learning progress."""
    engine = _get_engine()
    progress = engine.get_progress(user_id)
    return {
        "user_id": user_id,
        "completion_pct": engine.completion_pct(user_id),
        "lessons_completed": [asdict(p) for p in progress],
        "next_lesson": asdict(engine.next_lesson(user_id))
        if engine.next_lesson(user_id)
        else None,
    }
