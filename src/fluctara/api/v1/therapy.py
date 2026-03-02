# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for AI Therapeutic Engine (Phase 31)."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from fluctara.api.v1.auth import _extract_user_id
from fluctara.therapy.engine import (
    _EXERCISES,
    _MEASURES,
    TherapyEngine,
)


def _require_auth(request: Request) -> str:
    return _extract_user_id(request)


router = APIRouter(
    prefix="/api/v1/therapy",
    tags=["therapy"],
    dependencies=[Depends(_require_auth)],
)

_engine: TherapyEngine | None = None


def _lazy() -> TherapyEngine:
    global _engine
    if _engine is None:
        _engine = TherapyEngine()
    return _engine


class StartSessionRequest(BaseModel):
    user_id: str = "default"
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
    user_id: str = "default"
    score: int = Field(5, ge=1, le=10)
    energy: int = Field(5, ge=1, le=10)
    anxiety: int = Field(5, ge=1, le=10)
    sleep_hours: float = Field(7.0, ge=0.0, le=24.0)


class AnalyzeTextRequest(BaseModel):
    text: str


class RecommendRequest(BaseModel):
    user_id: str = "default"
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
    user_id: str = "default"
    responses: list[int]


# --- Session ---


@router.post("/session/start")
def start_session(req: StartSessionRequest):
    return _lazy().start_session(req.user_id, req.framework)


@router.post("/session/{session_id}/message")
def send_message(session_id: str, req: MessageRequest):
    try:
        return _lazy().process_message(session_id, req.text)
    except KeyError:
        raise HTTPException(404, "Session not found") from None


@router.post("/session/{session_id}/end")
def end_session(session_id: str):
    try:
        return _lazy().end_session(session_id)
    except KeyError:
        raise HTTPException(404, "Session not found") from None


@router.get("/session/{session_id}")
def get_session(session_id: str):
    try:
        return _lazy().get_session(session_id)
    except KeyError:
        raise HTTPException(404, "Session not found") from None


# --- Analysis ---


@router.post("/analyze/text")
def analyze_text(req: AnalyzeTextRequest):
    return _lazy().analyzer.analyze_text(req.text)


# --- Interventions ---


@router.post("/interventions/recommend")
def recommend_interventions(req: RecommendRequest):
    return {
        "exercises": _lazy().interventions.recommend(
            req.user_id, req.emotional_state, req.framework, req.context
        )
    }


@router.get("/exercises")
def list_exercises(framework: str | None = None):
    exs = _EXERCISES if not framework else [e for e in _EXERCISES if e.framework == framework]
    return {"exercises": [asdict(e) for e in exs]}


@router.get("/exercises/categories")
def list_exercise_categories():
    cats = sorted({e.category for e in _EXERCISES})
    return {"categories": cats}


@router.get("/exercises/{exercise_id}")
def get_exercise(exercise_id: str):
    ex = next((e for e in _EXERCISES if e.id == exercise_id), None)
    if not ex:
        raise HTTPException(404, "Exercise not found")
    return asdict(ex)


# --- Content Generation ---


@router.post("/content/affirmation")
def get_affirmation(req: AffirmationRequest):
    return _lazy().content.generate_affirmation(req.category, req.context)


@router.post("/content/journaling")
def get_journaling_prompt(req: JournalingRequest):
    return _lazy().content.generate_journaling_prompt(req.category)


@router.post("/content/meditation")
def get_meditation_script(req: MeditationRequest):
    return _lazy().content.generate_meditation_script(req.theme, req.duration_minutes)


@router.post("/content/reframe")
def get_cognitive_reframe(req: ReframeRequest):
    return _lazy().content.generate_cognitive_reframe(req.thought, req.distortions)


# --- Assessments ---


@router.get("/assessments")
def list_assessments():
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
def get_assessment(measure_id: str):
    try:
        return _lazy().outcomes.get_assessment(measure_id)
    except KeyError:
        raise HTTPException(404, "Measure not found") from None


@router.post("/assessments/{measure_id}/score")
def score_assessment(measure_id: str, req: ScoreAssessmentRequest):
    try:
        return _lazy().outcomes.score_assessment(measure_id, req.responses, req.user_id)
    except KeyError:
        raise HTTPException(404, "Measure not found") from None


@router.get("/assessments/{measure_id}/progress/{user_id}")
def get_progress(measure_id: str, user_id: str):
    try:
        _lazy().outcomes.get_assessment(measure_id)
    except KeyError:
        raise HTTPException(404, "Measure not found") from None
    return _lazy().outcomes.get_progress(user_id, measure_id)


# --- Profile ---


@router.get("/profile/{user_id}")
def get_profile(user_id: str):
    return _lazy().get_profile(user_id)


@router.patch("/profile/{user_id}")
def update_profile(user_id: str, req: UpdateProfileRequest):
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    return _lazy().update_profile(user_id, updates)


# --- Mood ---


@router.post("/mood/entry")
def log_mood(req: MoodEntryRequest):
    return _lazy().log_mood(req.user_id, req.score, req.energy, req.anxiety, req.sleep_hours)


@router.get("/mood/entries/{user_id}")
def get_mood_entries(user_id: str, limit: int = 30):
    return {"entries": _lazy().get_mood_entries(user_id, limit)}


@router.get("/mood/summary/{user_id}")
def get_mood_summary(user_id: str, days: int = 7):
    return _lazy().get_mood_summary(user_id, days)


# --- Frameworks & Resources ---


@router.get("/frameworks")
def list_frameworks():
    return {
        "frameworks": [
            {"id": f.value, "name": f.name}
            for f in __import__(
                "fluctara.therapy.engine", fromlist=["TherapyFramework"]
            ).TherapyFramework
        ]
    }


@router.get("/crisis-resources")
def get_crisis_resources():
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
