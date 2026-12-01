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

Authorisation. Lesson progress is a per-account record keyed by the
learner's id, so every progress read and write is bound to the
authenticated caller. `complete_lesson` records the completion under
the bearer-token subject only — a request-supplied `user_id` is not
honoured (it would let a caller forge completions into another
account). The `/progress/{user_id}` and `/next/{user_id}` path
segments are a frontend-URL convenience that is deliberately vestigial:
the caller's own progress is served regardless of the id in the path,
so one learner cannot read another's completion history or inferred
next lesson. The lesson catalogue (`/lessons`, `/lessons/{id}`) is
shared, non-personal reference content and is not scoped.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends

from fluctara.api.v1.deps import get_current_user_id

if TYPE_CHECKING:
    from fluctara.content.educational import LessonLibrary


edu_router = APIRouter(prefix="/api/v1/education", tags=["education"])
_edu: LessonLibrary | None = None


def _get_edu() -> LessonLibrary:
    global _edu
    if _edu is None:
        from fluctara.content.educational import LessonLibrary

        _edu = LessonLibrary()
    return _edu


def erase_user_data(user_id: str) -> int:
    """Remove held progress for the account without initialising the lesson library."""
    return _edu.erase_user(user_id) if _edu is not None else 0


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
    user_id: str = Depends(get_current_user_id),
    quiz_score: float | None = None,
) -> Any:
    # The completion is always recorded under the bearer-token subject; a
    # still-sent `?user_id=` query is an undeclared parameter and is ignored
    # by FastAPI, so a caller cannot forge a completion into another account.
    progress = _get_edu().complete_lesson(user_id, lesson_id, quiz_score)
    return asdict(progress)


@edu_router.get("/progress")
async def get_progress(user_id: str = Depends(get_current_user_id)) -> Any:
    edu = _get_edu()
    return {
        "progress": [asdict(p) for p in edu.get_progress(user_id)],
        "completion_pct": edu.completion_pct(user_id),
    }


@edu_router.get("/progress/{path_user_id}")
async def get_progress_for_user(
    path_user_id: str, user_id: str = Depends(get_current_user_id)
) -> Any:
    # The path id is a frontend-URL convenience only: progress is always the
    # caller's own, never the account named in the path.
    del path_user_id
    edu = _get_edu()
    return {
        "progress": [asdict(p) for p in edu.get_progress(user_id)],
        "completion_pct": edu.completion_pct(user_id),
    }


@edu_router.get("/next")
async def next_lesson(user_id: str = Depends(get_current_user_id)) -> Any:
    ls = _get_edu().next_lesson(user_id)
    return asdict(ls) if ls else {"message": "All lessons completed"}


@edu_router.get("/next/{path_user_id}")
async def next_lesson_for_user(
    path_user_id: str, user_id: str = Depends(get_current_user_id)
) -> Any:
    # As with /progress/{path_user_id}: the caller's own next lesson only.
    del path_user_id
    ls = _get_edu().next_lesson(user_id)
    return asdict(ls) if ls else {"message": "All lessons completed"}
