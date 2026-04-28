# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Educational Content
"""Educational-lesson endpoints (list, detail, complete, progress,
next). Single responsibility: lesson progression for logged-in users.

Previously bundled in `cgp.py`; split per SHARED_CONTEXT rule 10.
Engine import (`fluctara.content.educational`) stays inside
`_get_edu` so module import stays lightweight — contract covered
by `tests/unit/test_startup.py::test_educational_defers_engine`.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends

from fluctara.api.v1.deps import get_current_user_id

if TYPE_CHECKING:
    from fluctara.content.educational import EducationalEngine


edu_router = APIRouter(prefix="/api/v1/education", tags=["education"])
_edu: EducationalEngine | None = None


def _get_edu() -> EducationalEngine:
    global _edu
    if _edu is None:
        from fluctara.content.educational import EducationalEngine

        _edu = EducationalEngine()
    return _edu


@edu_router.get("/lessons")
async def list_lessons(
    category: str | None = None, difficulty: str | None = None
) -> list[dict[str, Any]]:
    return [asdict(ls) for ls in _get_edu().list_lessons(category, difficulty)]


@edu_router.get("/lessons/{lesson_id}")
async def get_lesson(lesson_id: str) -> Any:
    ls = _get_edu().get_lesson(lesson_id)
    return asdict(ls) if ls else {"error": "Not found"}


@edu_router.post("/lessons/{lesson_id}/complete")
async def complete_lesson(
    lesson_id: str,
    user_id: str | None = None,
    current_user_id: str = Depends(get_current_user_id),
    quiz_score: float | None = None,
) -> Any:
    resolved_user_id = user_id or current_user_id
    progress = _get_edu().complete_lesson(resolved_user_id, lesson_id, quiz_score)
    return asdict(progress)


@edu_router.get("/progress")
async def get_progress(user_id: str = Depends(get_current_user_id)) -> Any:
    edu = _get_edu()
    return {
        "progress": [asdict(p) for p in edu.get_progress(user_id)],
        "completion_pct": edu.completion_pct(user_id),
    }


@edu_router.get("/progress/{user_id}")
async def get_progress_for_user(user_id: str) -> Any:
    edu = _get_edu()
    return {
        "progress": [asdict(p) for p in edu.get_progress(user_id)],
        "completion_pct": edu.completion_pct(user_id),
    }


@edu_router.get("/next")
async def next_lesson(user_id: str = Depends(get_current_user_id)) -> Any:
    ls = _get_edu().next_lesson(user_id)
    return asdict(ls) if ls else {"message": "All lessons completed"}


@edu_router.get("/next/{user_id}")
async def next_lesson_for_user(user_id: str) -> Any:
    ls = _get_edu().next_lesson(user_id)
    return asdict(ls) if ls else {"message": "All lessons completed"}
