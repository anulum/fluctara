# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Therapy
"""REST endpoints for the therapy suite: scripted sessions, exercises, questionnaires, mood.

**Safety (lead first):**
- Replies are templates, not a language model. A message that mentions self-harm is answered
  with crisis contacts and carries ``crisis_support``; a caller may pass ``region`` (ISO
  3166-1 alpha-2) to get that region's numbers. ``/crisis-resources`` lists every verified
  contact (:mod:`fluctara.wellness.crisis_support`).
- Questionnaires are scored by their developers' published rules
  (:mod:`fluctara.wellness.questionnaires`): a response set must answer every item with an
  allowed value (422 otherwise); an instrument Fluctara holds no licence or permission for
  is refused with 409; a PHQ-9 with item 9 above zero carries ``safety_flags`` and
  ``crisis_support`` whatever the total.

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
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, StrictInt, StringConstraints
from sqlalchemy.orm import Session

from fluctara.api.v1.auth import _extract_user_id
from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import biometric_choice_given, require_biometric_choice
from fluctara.db.deps import get_db
from fluctara.therapy.report_retention import reserve_reports
from fluctara.therapy.suite import _EXERCISES, TherapyFramework, TherapySuite
from fluctara.wellness.crisis_support import crisis_support
from fluctara.wellness.questionnaires.catalogue import QUESTIONNAIRES
from fluctara.wellness.questionnaires.scoring import QuestionnaireUnavailableError, ResponseError

MAX_TEXT = 4000
"""Longest message, thought or text accepted for analysis."""

ProfileEntry = Annotated[str, StringConstraints(max_length=256)]
Region = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]


def _require_auth(request: Request) -> str:
    """Require a signed-in caller for every route."""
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
    """Framework a new session follows."""

    framework: str = Field("cbt", max_length=64)


class MessageRequest(BaseModel):
    """A message in a session; ``region`` selects the crisis contacts offered."""

    text: str = Field(min_length=1, max_length=MAX_TEXT)
    region: Region | None = None


class UpdateProfileRequest(BaseModel):
    """Profile fields to replace; omitted fields are kept."""

    preferred_framework: str | None = Field(None, max_length=64)
    presenting_concerns: list[ProfileEntry] | None = Field(None, max_length=32)
    goals: list[ProfileEntry] | None = Field(None, max_length=32)
    strengths: list[ProfileEntry] | None = Field(None, max_length=32)
    coping_strategies: list[ProfileEntry] | None = Field(None, max_length=32)


class MoodEntryRequest(BaseModel):
    """One mood entry."""

    score: int = Field(5, ge=1, le=10)
    energy: int = Field(5, ge=1, le=10)
    anxiety: int = Field(5, ge=1, le=10)
    sleep_hours: float = Field(7.0, ge=0.0, le=24.0, allow_inf_nan=False)


class AnalyzeTextRequest(BaseModel):
    """Text to analyse with the word lists."""

    text: str = Field(min_length=1, max_length=MAX_TEXT)


class RecommendRequest(BaseModel):
    """State and framework to recommend exercises for."""

    emotional_state: str = Field("neutral", max_length=32)
    framework: str = Field("cbt", max_length=64)
    context: str | None = Field(None, max_length=1000)


class AffirmationRequest(BaseModel):
    """Affirmation category."""

    category: str = Field("self_worth", max_length=64)
    context: str | None = Field(None, max_length=1000)


class JournalingRequest(BaseModel):
    """Journaling prompt category."""

    category: str = Field("gratitude", max_length=64)


class MeditationRequest(BaseModel):
    """Meditation theme and length."""

    theme: str = Field("breath", max_length=64)
    duration_minutes: int = Field(10, ge=1, le=60)


class ReframeRequest(BaseModel):
    """A thought and the distortions to prompt reframes for."""

    thought: str = Field(min_length=1, max_length=MAX_TEXT)
    distortions: list[Annotated[str, StringConstraints(max_length=64)]] = Field(
        default_factory=list, max_length=16
    )


class ScoreAssessmentRequest(BaseModel):
    """One answer per item, in item order; booleans and strings are refused."""

    responses: list[StrictInt] = Field(max_length=64)


# --- Session ---


@router.post("/session/start")
def start_session(
    req: StartSessionRequest,
    user_id: str = Depends(get_current_user_id),
    suite: TherapySuite = Depends(_suite),
) -> Any:
    """Start a scripted session for the caller."""
    return suite.start_session(user_id, req.framework)


@router.post("/session/{session_id}/message")
def send_message(
    session_id: str,
    req: MessageRequest,
    user_id: str = Depends(get_current_user_id),
    suite: TherapySuite = Depends(_suite),
) -> Any:
    """Send a message; self-harm language is answered with crisis contacts."""
    try:
        return suite.process_message(session_id, req.text, user_id, req.region)
    except KeyError:
        raise HTTPException(404, "Session not found") from None


@router.post("/session/{session_id}/end")
def end_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: TherapySuite = Depends(_suite),
) -> Any:
    """End the caller's session."""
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
    """Return the caller's session."""
    try:
        return suite.get_session(session_id, user_id)
    except KeyError:
        raise HTTPException(404, "Session not found") from None


# --- Analysis ---


@router.post("/analyze/text")
def analyze_text(req: AnalyzeTextRequest, suite: TherapySuite = Depends(_suite)) -> Any:
    """Return the word-list analysis of a text."""
    return suite.analyzer.analyze_text(req.text)


# --- Interventions ---


@router.post("/interventions/recommend")
def recommend_interventions(
    req: RecommendRequest,
    user_id: str = Depends(get_current_user_id),
    suite: TherapySuite = Depends(_suite),
) -> Any:
    """Keep framework browsing open and check consent for a supplied state or context."""
    if "emotional_state" in req.model_fields_set or req.context:
        require_biometric_choice(user_id)
    return {
        "exercises": suite.interventions.recommend(
            user_id, req.emotional_state, req.framework, req.context
        )
    }


@router.get("/exercises")
def list_exercises(framework: str | None = None) -> Any:
    """Return the exercise library, optionally of one framework."""
    exs = _EXERCISES if not framework else [e for e in _EXERCISES if e.framework == framework]
    return {"exercises": [asdict(e) for e in exs]}


@router.get("/exercises/categories")
def list_exercise_categories() -> Any:
    """Return the exercise categories."""
    cats = sorted({e.category for e in _EXERCISES})
    return {"categories": cats}


@router.get("/exercises/{exercise_id}")
def get_exercise(exercise_id: str) -> Any:
    """Return one exercise."""
    ex = next((e for e in _EXERCISES if e.id == exercise_id), None)
    if not ex:
        raise HTTPException(404, "Exercise not found")
    return asdict(ex)


# --- Content Generation ---


@router.post("/content/affirmation")
def get_affirmation(req: AffirmationRequest, suite: TherapySuite = Depends(_suite)) -> Any:
    """Return a template affirmation."""
    return suite.content.generate_affirmation(req.category, req.context)


@router.post("/content/journaling")
def get_journaling_prompt(req: JournalingRequest, suite: TherapySuite = Depends(_suite)) -> Any:
    """Return a template journaling prompt."""
    return suite.content.generate_journaling_prompt(req.category)


@router.post("/content/meditation")
def get_meditation_script(req: MeditationRequest, suite: TherapySuite = Depends(_suite)) -> Any:
    """Return a template meditation script."""
    return suite.content.generate_meditation_script(req.theme, req.duration_minutes)


@router.post("/content/reframe")
def get_cognitive_reframe(req: ReframeRequest, suite: TherapySuite = Depends(_suite)) -> Any:
    """Return reframe prompts for a thought."""
    return suite.content.generate_cognitive_reframe(req.thought, req.distortions)


# --- Assessments ---


@router.get("/assessments")
def list_assessments() -> Any:
    """Return every questionnaire with its range, direction and availability."""
    return {"measures": [q.summary() for q in QUESTIONNAIRES]}


@router.get("/assessments/{measure_id}")
def get_assessment(measure_id: str, suite: TherapySuite = Depends(_suite)) -> Any:
    """Return a questionnaire's definition: items, options, bands, sources and licence."""
    try:
        return suite.outcomes.get_assessment(measure_id)
    except KeyError:
        raise HTTPException(404, "Measure not found") from None


def _admit_report(suite: TherapySuite, user_id: str) -> None:
    """Order the final consent check against purges in other workers."""
    reserve_reports(suite, user_id)
    require_biometric_choice(user_id)


@router.post("/assessments/{measure_id}/score")
def score_assessment(
    measure_id: str,
    req: ScoreAssessmentRequest,
    user_id: str = Depends(get_current_user_id),
    suite: TherapySuite = Depends(_suite),
) -> Any:
    """Score and store the caller's answers (404 unknown, 409 unavailable, 422 invalid)."""
    require_biometric_choice(user_id)
    try:
        return suite.outcomes.score_assessment(
            measure_id, req.responses, user_id, before_write=lambda: _admit_report(suite, user_id)
        )
    except KeyError:
        raise HTTPException(404, "Measure not found") from None
    except QuestionnaireUnavailableError as exc:
        raise HTTPException(409, str(exc)) from None
    except ResponseError as exc:
        raise HTTPException(422, str(exc)) from None


@router.get("/assessments/{measure_id}/progress")
def get_progress(
    measure_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: TherapySuite = Depends(_suite),
) -> Any:
    """Return the caller's results for a questionnaire, rescored by the current rules."""
    require_biometric_choice(user_id)
    try:
        return suite.outcomes.get_progress(user_id, measure_id)
    except KeyError:
        raise HTTPException(404, "Measure not found") from None


# --- Profile ---


@router.get("/profile")
def get_profile(
    user_id: str = Depends(get_current_user_id), suite: TherapySuite = Depends(_suite)
) -> Any:
    """Return the caller's therapy profile."""
    profile = suite.get_profile(user_id)
    return profile if biometric_choice_given(user_id) else {**profile, "mood_entries": []}


@router.patch("/profile")
def update_profile(
    req: UpdateProfileRequest,
    user_id: str = Depends(get_current_user_id),
    suite: TherapySuite = Depends(_suite),
) -> Any:
    """Replace the supplied profile fields."""
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    profile = suite.update_profile(user_id, updates)
    return profile if biometric_choice_given(user_id) else {**profile, "mood_entries": []}


# --- Mood ---


@router.post("/mood/entry")
def log_mood(
    req: MoodEntryRequest,
    user_id: str = Depends(get_current_user_id),
    suite: TherapySuite = Depends(_suite),
) -> Any:
    """Record a mood entry."""
    require_biometric_choice(user_id)
    return suite.log_mood(
        user_id,
        req.score,
        req.energy,
        req.anxiety,
        req.sleep_hours,
        before_write=lambda: _admit_report(suite, user_id),
    )


@router.get("/mood/entries")
def get_mood_entries(
    user_id: str = Depends(get_current_user_id),
    limit: Annotated[int, Query(ge=1, le=365)] = 30,
    suite: TherapySuite = Depends(_suite),
) -> Any:
    """Return the caller's latest mood entries."""
    require_biometric_choice(user_id)
    return {"entries": suite.get_mood_entries(user_id, limit)}


@router.get("/mood/summary")
def get_mood_summary(
    user_id: str = Depends(get_current_user_id),
    days: Annotated[int, Query(ge=1, le=365)] = 7,
    suite: TherapySuite = Depends(_suite),
) -> Any:
    """Return averages of the caller's recent mood entries."""
    require_biometric_choice(user_id)
    return suite.get_mood_summary(user_id, days)


# --- Frameworks & Resources ---


@router.get("/frameworks")
def list_frameworks() -> Any:
    """Return the therapeutic frameworks."""
    return {"frameworks": [{"id": f.value, "name": f.name} for f in TherapyFramework]}


@router.get("/crisis-resources")
def get_crisis_resources(region: Annotated[Region | None, Query()] = None) -> Any:
    """Return verified crisis helplines and emergency numbers, for one region when given."""
    return crisis_support(region)
