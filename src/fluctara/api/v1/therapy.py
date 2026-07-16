# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Therapy
"""REST endpoints for the AI therapy suite.

**Authorisation (lead first):**
- A therapy session is a per-account resource — it holds a mental-health
  conversation history, presenting concerns and an emotional trajectory. It is
  created for the authenticated caller by ``/session/start``. The session-id
  routes (``/session/{session_id}`` read, ``/session/{session_id}/message``
  and ``/session/{session_id}/end``) bind ``get_current_user_id`` and resolve
  through ``TherapySuite._owned_session``, which returns 404 (identical to
  "missing") for a session owned by another account — no existence oracle over
  another account's therapy history. The stateless content, exercise,
  assessment-catalogue, framework and crisis-resource routes carry no per-user
  state and are guarded by bearer authentication alone.

**Persistence:**
- Sessions, profiles, mood entries and scored assessments are ORM-backed
  (``GenericStore``, engine ``"therapy"``): every stateful route resolves a
  request-scoped ``TherapySuite`` behind ``Depends(get_db)``, so a
  conversation survives restarts. The former module-global in-memory suite is
  gone. The stateless analysis/content/catalogue routes share the same
  dependency purely for uniform construction — they read and write nothing.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from fluctara.api.v1.auth import _extract_user_id
from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import get_db
from fluctara.therapy.suite import (
    _EXERCISES,
    _MEASURES,
    TherapySuite,
)


def _require_auth(request: Request) -> str:
    return _extract_user_id(request)


def _suite(db: Session = Depends(get_db)) -> TherapySuite:
    """Request-scoped ORM-backed therapy suite."""
    return TherapySuite(db=db)


router = APIRouter(
    prefix="/api/v1/therapy",
    tags=["therapy"],
    dependencies=[Depends(_require_auth)],
)


class StartSessionRequest(BaseModel):
    framework: str = "cbt"


class MessageRequest(BaseModel):
    text: str


class UpdateProfileRequest(BaseModel):
    preferred_framework: str | None = None
    presenting_concerns: list[str] | None = None
    goals: list[str] | None = None
    strengths: list[str] | None = None
    coping_strategies: list[str] | None = None


class MoodEntryRequest(BaseModel):
    score: int = Field(5, ge=1, le=10)
    energy: int = Field(5, ge=1, le=10)
    anxiety: int = Field(5, ge=1, le=10)
    sleep_hours: float = Field(7.0, ge=0.0, le=24.0)


class AnalyzeTextRequest(BaseModel):
    text: str


class RecommendRequest(BaseModel):
    emotional_state: str = "neutral"
    framework: str = "cbt"
    context: str | None = None


class AffirmationRequest(BaseModel):
    category: str = "self_worth"
    context: str | None = None


class JournalingRequest(BaseModel):
    category: str = "gratitude"


class MeditationRequest(BaseModel):
    theme: str = "breath"
    duration_minutes: int = Field(10, ge=1, le=60)


class ReframeRequest(BaseModel):
    thought: str
    distortions: list[str] = Field(default_factory=list)


class ScoreAssessmentRequest(BaseModel):
    responses: list[int]


# --- Session ---


@router.post("/session/start")
def start_session(
    req: StartSessionRequest,
    user_id: str = Depends(get_current_user_id),
    suite: TherapySuite = Depends(_suite),
) -> Any:
    return suite.start_session(user_id, req.framework)


@router.post("/session/{session_id}/message")
def send_message(
    session_id: str,
    req: MessageRequest,
    user_id: str = Depends(get_current_user_id),
    suite: TherapySuite = Depends(_suite),
) -> Any:
    try:
        return suite.process_message(session_id, req.text, user_id)
    except KeyError:
        raise HTTPException(404, "Session not found") from None


@router.post("/session/{session_id}/end")
def end_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: TherapySuite = Depends(_suite),
) -> Any:
    try:
        return suite.end_session(session_id, user_id)
    except KeyError:
        raise HTTPException(404, "Session not found") from None


@router.get("/session/{session_id}")
def get_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: TherapySuite = Depends(_suite),
) -> Any:
    try:
        return suite.get_session(session_id, user_id)
    except KeyError:
        raise HTTPException(404, "Session not found") from None


# --- Analysis ---


@router.post("/analyze/text")
def analyze_text(req: AnalyzeTextRequest, suite: TherapySuite = Depends(_suite)) -> Any:
    return suite.analyzer.analyze_text(req.text)


# --- Interventions ---


@router.post("/interventions/recommend")
def recommend_interventions(
    req: RecommendRequest,
    user_id: str = Depends(get_current_user_id),
    suite: TherapySuite = Depends(_suite),
) -> Any:
    return {
        "exercises": suite.interventions.recommend(
            user_id, req.emotional_state, req.framework, req.context
        )
    }


@router.get("/exercises")
def list_exercises(framework: str | None = None) -> Any:
    exs = _EXERCISES if not framework else [e for e in _EXERCISES if e.framework == framework]
    return {"exercises": [asdict(e) for e in exs]}


@router.get("/exercises/categories")
def list_exercise_categories() -> Any:
    cats = sorted({e.category for e in _EXERCISES})
    return {"categories": cats}


@router.get("/exercises/{exercise_id}")
def get_exercise(exercise_id: str) -> Any:
    ex = next((e for e in _EXERCISES if e.id == exercise_id), None)
    if not ex:
        raise HTTPException(404, "Exercise not found")
    return asdict(ex)


# --- Content Generation ---


@router.post("/content/affirmation")
def get_affirmation(req: AffirmationRequest, suite: TherapySuite = Depends(_suite)) -> Any:
    return suite.content.generate_affirmation(req.category, req.context)


@router.post("/content/journaling")
def get_journaling_prompt(req: JournalingRequest, suite: TherapySuite = Depends(_suite)) -> Any:
    return suite.content.generate_journaling_prompt(req.category)


@router.post("/content/meditation")
def get_meditation_script(req: MeditationRequest, suite: TherapySuite = Depends(_suite)) -> Any:
    return suite.content.generate_meditation_script(req.theme, req.duration_minutes)


@router.post("/content/reframe")
def get_cognitive_reframe(req: ReframeRequest, suite: TherapySuite = Depends(_suite)) -> Any:
    return suite.content.generate_cognitive_reframe(req.thought, req.distortions)


# --- Assessments ---


@router.get("/assessments")
def list_assessments() -> Any:
    return {
        "measures": [
            {
                "id": k,
                "name": v["name"],
                "full_name": v["full_name"],
                "min": v["min"],
                "max": v["max"],
            }
            for k, v in _MEASURES.items()
        ]
    }


@router.get("/assessments/{measure_id}")
def get_assessment(measure_id: str, suite: TherapySuite = Depends(_suite)) -> Any:
    try:
        return suite.outcomes.get_assessment(measure_id)
    except KeyError:
        raise HTTPException(404, "Measure not found") from None


@router.post("/assessments/{measure_id}/score")
def score_assessment(
    measure_id: str,
    req: ScoreAssessmentRequest,
    user_id: str = Depends(get_current_user_id),
    suite: TherapySuite = Depends(_suite),
) -> Any:
    try:
        return suite.outcomes.score_assessment(measure_id, req.responses, user_id)
    except KeyError:
        raise HTTPException(404, "Measure not found") from None


@router.get("/assessments/{measure_id}/progress")
def get_progress(
    measure_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: TherapySuite = Depends(_suite),
) -> Any:
    try:
        suite.outcomes.get_assessment(measure_id)
    except KeyError:
        raise HTTPException(404, "Measure not found") from None
    return suite.outcomes.get_progress(user_id, measure_id)


# --- Profile ---


@router.get("/profile")
def get_profile(
    user_id: str = Depends(get_current_user_id), suite: TherapySuite = Depends(_suite)
) -> Any:
    return suite.get_profile(user_id)


@router.patch("/profile")
def update_profile(
    req: UpdateProfileRequest,
    user_id: str = Depends(get_current_user_id),
    suite: TherapySuite = Depends(_suite),
) -> Any:
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    return suite.update_profile(user_id, updates)


# --- Mood ---


@router.post("/mood/entry")
def log_mood(
    req: MoodEntryRequest,
    user_id: str = Depends(get_current_user_id),
    suite: TherapySuite = Depends(_suite),
) -> Any:
    return suite.log_mood(user_id, req.score, req.energy, req.anxiety, req.sleep_hours)


@router.get("/mood/entries")
def get_mood_entries(
    user_id: str = Depends(get_current_user_id),
    limit: int = 30,
    suite: TherapySuite = Depends(_suite),
) -> Any:
    return {"entries": suite.get_mood_entries(user_id, limit)}


@router.get("/mood/summary")
def get_mood_summary(
    user_id: str = Depends(get_current_user_id),
    days: int = 7,
    suite: TherapySuite = Depends(_suite),
) -> Any:
    return suite.get_mood_summary(user_id, days)


# --- Frameworks & Resources ---


@router.get("/frameworks")
def list_frameworks() -> Any:
    return {
        "frameworks": [
            {"id": f.value, "name": f.name}
            for f in __import__(
                "fluctara.therapy.suite", fromlist=["TherapyFramework"]
            ).TherapyFramework
        ]
    }


@router.get("/crisis-resources")
def get_crisis_resources() -> Any:
    return {
        "resources": [
            {
                "region": "US",
                "name": "988 Suicide & Crisis Lifeline",
                "contact": "988",
                "type": "phone",
            },
            {
                "region": "US",
                "name": "Crisis Text Line",
                "contact": "Text HOME to 741741",
                "type": "sms",
            },
            {"region": "UK", "name": "Samaritans", "contact": "116 123", "type": "phone"},
            {
                "region": "International",
                "name": "IASP Directory",
                "contact": "https://www.iasp.info/resources/Crisis_Centres/",
                "type": "web",
            },
        ]
    }
