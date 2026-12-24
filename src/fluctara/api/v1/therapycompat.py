# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — AI Therapy Suite Standalone Compatibility
"""Standalone-compatible /api/v3/therapy/* routes.

Mirrors the contract surface of CCW Standalone AI
therapy suite — therapy session lifecycle, emotional analysis,
intervention recommendations, content generation (affirmations,
journaling prompts, meditation scripts, cognitive reframing),
standardised outcome assessments, user therapy profiles, mood
tracking, framework catalogue, and crisis resources.

**Safety (lead first):**
- A message recognised as self-harm language by
  :func:`fluctara.wellness.crisis_support.mentions_self_harm` sets crisis level
  ``severe`` and is answered with crisis contacts, which the response also carries as
  ``crisis_support`` (optional ``region``, ISO 3166-1 alpha-2). ``/crisis-resources``
  lists the verified contacts.
- PHQ-9 and GAD-7 are scored by :mod:`fluctara.wellness.questionnaires`: every item must
  be answered with 0-3 (400 otherwise), bands follow the published ranges (PHQ-9 15-19 is
  ``moderately_severe``), and a PHQ-9 with item 9 above zero carries ``safety_flags`` and
  ``crisis_support``.

**Caveats (lead first):**
- Closed-form stub only — there is NO language model, NO clinical NLU,
  NO emotional sentiment model and NO trained intervention recommender.
  Every response is a static template or deterministic heuristic.
- THIS COMPAT MODULE IS NOT A THERAPEUTIC TOOL. It must NOT be
  deployed in any patient-facing or clinical context. The crisis
  resources endpoint is informational only and is NOT a substitute
  for emergency services.
- Sessions, profiles, mood entries, and assessment scores persist in the
  shared store (see :class:`~fluctara.therapy.orm_compat_store.
  ORMTherapyCompatStore`) and — because they are protected health information —
  are sealed at rest (AES-GCM) when a PHI key is configured. Each session is
  owned by the account that started it and each profile is private to its user;
  a non-owner is refused identically to a missing record. PHI writes append an
  audit entry (metadata only, never conversation content).
- Cognitive reframing returns canned suggestions. Affirmations
  rotate through a 3-item template list per category.
- Mood "trends" are a one-bit improving/not-improving comparison
  between first and last entry, NO time-series analysis.
- Tests verify SHAPE only — they do NOT verify clinical validity,
  framework fidelity, or assessment scoring accuracy.

**Contract-locked American spellings (do NOT rename):**
- `cognitive_behavioral_therapy`, `dialectical_behavior_therapy`,
  `motivational_interviewing` are wire-level framework IDs.
- `personalization`, `behavior`, `behaviors`, and `analyzer` appear
  in standalone descriptions and JSON keys.
- `favorite_exercises` JSON key is contract-locked.
- All preserved verbatim per the standalone wire contract.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from threading import RLock
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StringConstraints

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.db.deps import Session, get_db
from fluctara.therapy.orm_compat_store import ORMTherapyCompatStore
from fluctara.therapy.report_retention import reserve_reports
from fluctara.wellness.crisis_support import (
    DIRECTORY,
    crisis_reply,
    crisis_support,
    mentions_self_harm,
)
from fluctara.wellness.distortion_cues import DISTORTION_CUES, matches_cue
from fluctara.wellness.questionnaires.catalogue import GAD7, PHQ9, Questionnaire
from fluctara.wellness.questionnaires.scoring import ResponseError, score_responses

MAX_TEXT = 4000
"""Longest message, note or thought accepted."""

ShortText = Annotated[str, StringConstraints(max_length=256)]
Region = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]

router = APIRouter(prefix="/api/v3/therapy", tags=["therapy"])


def _engine(db: Session = Depends(get_db)) -> ORMTherapyCompatStore:
    return ORMTherapyCompatStore(db=db)


# -----------------------------------------------------------------------------
# Enums (American spellings preserved per standalone wire contract)
# -----------------------------------------------------------------------------


# Contract-locked: standalone uses American "behavioral", "behavior",
# "motivational" — these are part of the public framework ID surface.
class TherapyFrameworkEnum(StrEnum):
    """Framework identifiers of the compatibility wire."""

    CBT = "cognitive_behavioral_therapy"  # American — contract-locked
    ACT = "acceptance_commitment_therapy"
    DBT = "dialectical_behavior_therapy"  # American — contract-locked
    MI = "motivational_interviewing"  # American — contract-locked
    MBCT = "mindfulness_based_cognitive_therapy"
    SOLUTION_FOCUSED = "solution_focused_brief_therapy"


class CrisisLevel(StrEnum):
    """Crisis level a message suggests; ``severe`` is self-harm language."""

    NONE = "none"
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    SEVERE = "severe"


class SessionPhase(StrEnum):
    """Stage of a compatibility session."""

    INTAKE = "intake"
    EXPLORATION = "exploration"
    INTERVENTION = "intervention"
    CONSOLIDATION = "consolidation"
    CLOSURE = "closure"


# -----------------------------------------------------------------------------
# Static catalogues — closed-form stand-ins for the standalone engine state
# -----------------------------------------------------------------------------


_FRAMEWORKS_CATALOGUE: list[dict[str, Any]] = [
    {
        "id": "cognitive_behavioral_therapy",
        "name": "Cognitive Behavioral Therapy (CBT)",
        "description": (
            "Focuses on identifying and changing negative thought patterns and behaviours"
        ),
        "best_for": ["Depression", "Anxiety", "Phobias", "OCD"],
        "key_techniques": [
            "Cognitive restructuring",
            "Behavioral experiments",
            "Thought records",
        ],
    },
    {
        "id": "acceptance_commitment_therapy",
        "name": "Acceptance and Commitment Therapy (ACT)",
        "description": (
            "Emphasises acceptance of thoughts and feelings while committing to values-based action"
        ),
        "best_for": ["Chronic pain", "Anxiety", "Depression", "Stress"],
        "key_techniques": ["Cognitive defusion", "Values clarification", "Mindfulness"],
    },
    {
        "id": "dialectical_behavior_therapy",
        "name": "Dialectical Behavior Therapy (DBT)",
        "description": "Combines cognitive-behavioural techniques with mindfulness practices",
        "best_for": [
            "Borderline personality",
            "Self-harm",
            "Emotional dysregulation",
        ],
        "key_techniques": [
            "Distress tolerance",
            "Emotion regulation",
            "Interpersonal effectiveness",
        ],
    },
    {
        "id": "motivational_interviewing",
        "name": "Motivational Interviewing (MI)",
        "description": "A collaborative approach to strengthen motivation for change",
        "best_for": ["Addiction", "Behaviour change", "Ambivalence"],
        "key_techniques": [
            "Reflective listening",
            "Exploring ambivalence",
            "Supporting self-efficacy",
        ],
    },
    {
        "id": "mindfulness_based_cognitive_therapy",
        "name": "Mindfulness-Based Cognitive Therapy (MBCT)",
        "description": "Combines mindfulness meditation with cognitive therapy",
        "best_for": ["Recurrent depression", "Anxiety", "Stress"],
        "key_techniques": [
            "Mindfulness meditation",
            "Body awareness",
            "Thought observation",
        ],
    },
    {
        "id": "solution_focused_brief_therapy",
        "name": "Solution-Focused Brief Therapy (SFBT)",
        "description": "Focuses on solutions rather than problems, emphasising future goals",
        "best_for": ["Goal-setting", "Brief interventions", "Positive change"],
        "key_techniques": [
            "Miracle question",
            "Scaling questions",
            "Exception finding",
        ],
    },
]


_EXERCISES: list[dict[str, Any]] = [
    {
        "id": "ex_thought_record",
        "name": "Thought Record",
        "framework": "cognitive_behavioral_therapy",
        "category": "cognitive",
        "duration_minutes": 10,
        "description": "Capture a triggering situation and re-evaluate the automatic thought.",
    },
    {
        "id": "ex_box_breath",
        "name": "Box Breathing",
        "framework": "dialectical_behavior_therapy",
        "category": "somatic",
        "duration_minutes": 5,
        "description": "Inhale 4, hold 4, exhale 4, hold 4 — repeat for one cycle.",
    },
    {
        "id": "ex_values_compass",
        "name": "Values Compass",
        "framework": "acceptance_commitment_therapy",
        "category": "cognitive",
        "duration_minutes": 15,
        "description": "Identify your top three life values and one committed action.",
    },
    {
        "id": "ex_body_scan",
        "name": "Body Scan",
        "framework": "mindfulness_based_cognitive_therapy",
        "category": "somatic",
        "duration_minutes": 20,
        "description": "Slow attention sweep from feet to head, noting sensations.",
    },
]


_AFFIRMATION_TEMPLATES: dict[str, list[str]] = {
    "self_worth": [
        "I am enough exactly as I am.",
        "My worth is not dependent on my productivity.",
        "I deserve compassion, especially from myself.",
    ],
    "anxiety": [
        "This feeling will pass.",
        "I can handle uncertainty one breath at a time.",
        "I am safe in this present moment.",
    ],
    "growth": [
        "Every small step counts.",
        "I am learning and that is enough.",
        "Progress is not linear and that is okay.",
    ],
}


_JOURNALING_PROMPTS: dict[str, list[str]] = {
    "gratitude": [
        "List three small moments from today that you are grateful for.",
        "Who in your life are you thankful for right now and why?",
        "What part of your body are you grateful for today?",
    ],
    "self_reflection": [
        "What is one boundary you would like to honour this week?",
        "What is a recurring thought you have noticed lately?",
        "How would your most compassionate friend describe you?",
    ],
    "release": [
        "What is one thing you can let go of today?",
        "Write a letter to your worry — and then close the page.",
        "Describe a feeling you have been carrying. Where does it live in your body?",
    ],
}


_MEDITATION_SCRIPTS: dict[str, dict[str, Any]] = {
    "calm": {
        "title": "Calm Anchor",
        "duration_minutes": 10,
        "script": "Find a comfortable seat. Bring attention to your breath...",
    },
    "sleep": {
        "title": "Drift to Sleep",
        "duration_minutes": 15,
        "script": "Settle into bed. Notice the weight of your body...",
    },
    "focus": {
        "title": "Focused Attention",
        "duration_minutes": 8,
        "script": "Sit upright. Choose one anchor sensation...",
    },
}


_COGNITIVE_DISTORTIONS: dict[str, dict[str, Any]] = {
    "all_or_nothing": {
        "name": "All-or-Nothing Thinking",
        "description": "Seeing things in black and white categories.",
        "keywords": list(DISTORTION_CUES["all_or_nothing"]),
    },
    "catastrophising": {
        "name": "Catastrophising",
        "description": "Expecting the worst possible outcome.",
        "keywords": list(DISTORTION_CUES["catastrophizing"]),
    },
    "mind_reading": {
        "name": "Mind Reading",
        "description": "Assuming what others are thinking without evidence.",
        "keywords": list(DISTORTION_CUES["mind_reading"]),
    },
    "personalisation": {
        "name": "Personalisation",
        "description": "Taking responsibility for events outside your control.",
        "keywords": list(DISTORTION_CUES["personalization"]),
    },
}


def _compat_assessment(questionnaire: Questionnaire) -> dict[str, Any]:
    """Return a questionnaire in the compatibility wire shape.

    ``thresholds`` maps each band but the last to its upper score; a score above them all is
    in the last band.
    """
    return {
        "id": questionnaire.id,
        "name": f"{questionnaire.name} ({questionnaire.construct.title()})",
        "measures": questionnaire.construct,
        "questions": list(questionnaire.items),
        "max_score": questionnaire.max_score,
        "thresholds": {band.id: band.max_score for band in questionnaire.bands[:-1]},
    }


_QUESTIONNAIRES: dict[str, Questionnaire] = {PHQ9.id: PHQ9, GAD7.id: GAD7}
_ASSESSMENTS: dict[str, dict[str, Any]] = {
    key: _compat_assessment(value) for key, value in _QUESTIONNAIRES.items()
}


def _crisis_resources() -> dict[str, Any]:
    """Return the verified crisis contacts in the compatibility wire shape."""
    support = crisis_support()
    contacts = [
        {
            "name": contact["name"],
            "phone": contact["contact"],
            "country": contact["region"],
            "available": contact["hours"],
            "description": contact["cost"],
            "source": contact["source"],
        }
        for contact in support["helplines"] + support["emergency"]
    ]
    directory = {
        "name": DIRECTORY["name"],
        "website": DIRECTORY["url"],
        "description": DIRECTORY["description"],
    }
    return {
        "resources": [*contacts, directory],
        "safety_plan_components": [
            "Warning signs",
            "Internal coping strategies",
            "Social contacts for distraction",
            "People to ask for help",
            "Professionals to contact",
            "Making the environment safe",
        ],
        "important_note": support["note"],
        "verified_on": support["verified_on"],
    }


# -----------------------------------------------------------------------------
# Process-wide serialisation
# -----------------------------------------------------------------------------

# Session and profile state now lives in the sealed GenericStore via
# ORMTherapyCompatStore. This process-level lock preserves the original module's
# read-modify-write semantics across the per-request stores, so a session cannot
# be double-ended and a profile update cannot lose a concurrent session-history
# append (the store's per-request DB session does not serialise these across
# requests on its own).
_LOCK = RLock()


def _now() -> datetime:
    return datetime.now(UTC)


def _now_iso() -> str:
    return _now().isoformat()


def _new_session_id() -> str:
    return f"sess_{uuid.uuid4().hex[:12]}"


def _new_message_id() -> str:
    return f"msg_{uuid.uuid4().hex[:12]}"


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


class StartSessionRequest(BaseModel):
    """Framework a new session follows."""

    framework: str | None = Field("cognitive_behavioral_therapy", max_length=64)


class SendMessageRequest(BaseModel):
    """A message; ``region`` selects the crisis contacts offered."""

    message: str = Field(..., min_length=1, max_length=MAX_TEXT)
    region: Region | None = None


class EndSessionRequest(BaseModel):
    """Closing notes."""

    notes: str | None = Field("", max_length=MAX_TEXT)


class EmotionalAnalysisRequest(BaseModel):
    """Text to analyse, with optional biometrics echoed back."""

    text: str = Field(..., min_length=1, max_length=MAX_TEXT)
    biometrics: dict[str, Any] | None = Field(None, max_length=64)


class InterventionRequest(BaseModel):
    """State and framework to recommend exercises for."""

    emotional_state: dict[str, Any] = Field(max_length=64)
    framework: str | None = Field("cognitive_behavioral_therapy", max_length=64)
    context: dict[str, Any] | None = Field(None, max_length=64)


class AffirmationRequest(BaseModel):
    """Affirmation category; ``context['seed']`` picks the template."""

    category: str = Field(..., min_length=1, max_length=64)
    context: dict[str, Any] | None = Field(None, max_length=16)


class JournalingPromptRequest(BaseModel):
    """Prompt category and prompts already used."""

    category: str = Field(..., min_length=1, max_length=64)
    previous_entries: list[Annotated[str, StringConstraints(max_length=1000)]] | None = Field(
        None, max_length=64
    )


class MeditationScriptRequest(BaseModel):
    """Meditation theme, length and the name to address."""

    theme: str = Field(..., min_length=1, max_length=64)
    duration_minutes: int = Field(10, ge=1, le=120)
    user_name: str | None = Field(None, max_length=64)


class CognitiveReframeRequest(BaseModel):
    """A thought and optional distortions to reframe."""

    thought: str = Field(..., min_length=1, max_length=MAX_TEXT)
    distortions: list[Annotated[str, StringConstraints(max_length=64)]] = Field(
        default_factory=list, max_length=16
    )


class AssessmentResponseRequest(BaseModel):
    """One answer per item, in item order; booleans and strings are refused."""

    responses: list[StrictInt] = Field(..., min_length=1, max_length=64)


class MoodEntryRequest(BaseModel):
    """One mood entry."""

    model_config = ConfigDict(allow_inf_nan=False)
    mood_rating: int = Field(..., ge=1, le=10)
    energy_rating: int | None = Field(None, ge=1, le=10)
    anxiety_rating: int | None = Field(None, ge=1, le=10)
    notes: str | None = Field(None, max_length=MAX_TEXT)
    activities: list[Annotated[str, StringConstraints(max_length=128)]] | None = Field(
        None, max_length=32
    )
    sleep_hours: float | None = Field(None, ge=0, le=24)


class UserProfileUpdate(BaseModel):
    """Profile fields to replace; omitted fields are kept."""

    preferred_framework: str | None = Field(None, max_length=64)
    presenting_concerns: list[ShortText] | None = Field(None, max_length=32)
    goals: list[ShortText] | None = Field(None, max_length=32)
    strengths: list[ShortText] | None = Field(None, max_length=32)
    coping_strategies: list[ShortText] | None = Field(None, max_length=32)
    triggers: list[ShortText] | None = Field(None, max_length=32)


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------


def _parse_framework(value: str | None) -> TherapyFrameworkEnum:
    if not value:
        return TherapyFrameworkEnum.CBT
    try:
        return TherapyFrameworkEnum(value)
    except ValueError:
        return TherapyFrameworkEnum.CBT


def _default_profile(user_id: str) -> dict[str, Any]:
    """Build a fresh, unsaved therapy profile for ``user_id``."""
    return {
        "user_id": user_id,
        "created_at": _now_iso(),
        "preferred_framework": TherapyFrameworkEnum.CBT.value,
        "presenting_concerns": [],
        "goals": [],
        "strengths": [],
        "coping_strategies": [],
        "triggers": [],
        "session_history": [],
        "favorite_exercises": [],  # contract-locked American
        "crisis_plan": None,
        "mood_entries": [],
    }


def _load_or_create_profile(store: ORMTherapyCompatStore, user_id: str) -> dict[str, Any]:
    """Return the user's stored profile, or a fresh default the caller must save.

    Lazy get-or-create used by the write paths (session start, mood entry,
    assessment score): the returned dict is either the persisted profile or a
    new default, and the caller persists it via :meth:`store.save_profile` after
    mutating it — matching the original in-memory lazy-create behaviour.
    """
    profile = store.get_profile(user_id)
    if profile is None:
        profile = _default_profile(user_id)
    return profile


def _require_profile(store: ORMTherapyCompatStore, user_id: str) -> dict[str, Any]:
    profile = store.get_profile(user_id)
    if profile is None:
        raise HTTPException(404, f"Profile for user {user_id} not found")
    return profile


def _require_owned_session(
    store: ORMTherapyCompatStore, session_id: str, user_id: str
) -> dict[str, Any]:
    # A therapy session belongs to exactly one user (its `user_id`, bound at
    # start). A non-owner is refused with 404 — identical to a missing session —
    # so session ids cannot be probed and the conversation, crisis level, and
    # emotional trajectory (mental-health data) stay confidential to the owner.
    # Ownership is enforced on the store's owner column (never the payload), so a
    # foreign owner folds to the same None a missing id returns.
    session = store.get_owned_session(session_id, user_id)
    if session is None:
        raise HTTPException(404, f"Session {session_id} not found")
    return session


def _new_session(user_id: str, framework: TherapyFrameworkEnum) -> dict[str, Any]:
    session_id = _new_session_id()
    initial = {
        "id": _new_message_id(),
        "role": "assistant",
        "content": (
            f"Welcome. I'll guide you with a {framework.value.replace('_', ' ')} approach. "
            "What brings you here today?"
        ),
        "timestamp": _now_iso(),
        "emotional_tone": "neutral",
        "detected_distortions": [],
        "suggested_interventions": [],
    }
    return {
        "id": session_id,
        "user_id": user_id,
        "framework": framework.value,
        "phase": SessionPhase.INTAKE.value,
        "started_at": _now_iso(),
        "ended_at": None,
        "messages": [initial],
        "emotional_trajectory": [],
        "crisis_level": CrisisLevel.NONE.value,
        "interventions_used": [],
    }


def _heuristic_emotional_tone(text: str) -> str:
    lowered = text.lower()
    if any(w in lowered for w in ("happy", "joy", "great", "calm")):
        return "positive"
    if any(w in lowered for w in ("sad", "anxious", "afraid", "angry", "tired")):
        return "negative"
    return "neutral"


def _detect_distortions(text: str) -> list[str]:
    """Return the distortions whose cue phrases occur in ``text`` as whole words."""
    return [
        dist_id
        for dist_id, dist in _COGNITIVE_DISTORTIONS.items()
        if matches_cue(text, dist["keywords"])
    ]


def _heuristic_crisis_level(text: str) -> CrisisLevel:
    """Return the crisis level a message suggests; self-harm language is ``severe``."""
    lowered = text.lower()
    if mentions_self_harm(text):
        return CrisisLevel.SEVERE
    if any(p in lowered for p in ("hopeless", "worthless")):
        return CrisisLevel.HIGH
    if any(p in lowered for p in ("overwhelmed", "panicked")):
        return CrisisLevel.MODERATE
    return CrisisLevel.NONE


def _serialise_message(msg: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": msg["id"],
        "role": msg["role"],
        "content": msg["content"],
        "timestamp": msg["timestamp"],
        "emotional_tone": msg.get("emotional_tone"),
        "detected_distortions": msg.get("detected_distortions", []),
        "suggested_interventions": msg.get("suggested_interventions", []),
    }


def _basic_session_view(session: dict[str, Any]) -> dict[str, Any]:
    return {
        "session_id": session["id"],
        "user_id": session["user_id"],
        "framework": session["framework"],
        "phase": session["phase"],
        "started_at": session["started_at"],
        "ended_at": session["ended_at"],
        "message_count": len(session["messages"]),
        "messages": [_serialise_message(m) for m in session["messages"]],
        "emotional_trajectory": session["emotional_trajectory"],
        "crisis_level": session["crisis_level"],
        "interventions_used": session["interventions_used"],
    }


# -----------------------------------------------------------------------------
# Status
# -----------------------------------------------------------------------------


@router.get("/status")
def get_therapy_status(
    store: ORMTherapyCompatStore = Depends(_engine),
    user_id: Annotated[str | None, Depends(get_current_user_id)] = None,
) -> dict[str, Any]:
    """Return account counts for the authenticated caller.

    HTTP requests require authentication. Direct Python calls with only
    the store report the service state with zero visible records.
    """
    with _LOCK:
        return {
            "status": "operational",
            "phase": 31,
            "module": "ai_therapeutic_engine",
            "active_sessions": store.count_active_sessions(user_id),
            "total_profiles": store.count_profiles(user_id),
            "frameworks": len(_FRAMEWORKS_CATALOGUE),
        }


# -----------------------------------------------------------------------------
# Conversation lifecycle
# -----------------------------------------------------------------------------


@router.post("/session/start")
def start_therapy_session(
    request: StartSessionRequest,
    user_id: str = Depends(get_current_user_id),
    store: ORMTherapyCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Start a session for the caller."""
    framework = _parse_framework(request.framework)
    with _LOCK:
        session = _new_session(user_id, framework)
        store.save_session(session)
        reserve_reports(store, user_id)
        profile = _load_or_create_profile(store, user_id)
        profile["session_history"].append(session["id"])
        store.save_profile(profile)
        store.record_audit("therapy.session.start", user_id, "therapy_session", session["id"])
    return {
        "session_id": session["id"],
        "user_id": session["user_id"],
        "framework": session["framework"],
        "started_at": session["started_at"],
        "initial_message": session["messages"][0]["content"],
        "phase": session["phase"],
    }


@router.post("/session/{session_id}/message")
def send_therapy_message(
    session_id: str,
    request: SendMessageRequest,
    user_id: str = Depends(get_current_user_id),
    store: ORMTherapyCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Append a message and the template reply; self-harm language gets crisis contacts."""
    with _LOCK:
        session = _require_owned_session(store, session_id, user_id)
        if session["ended_at"] is not None:
            raise HTTPException(400, "Session has ended")
        tone = _heuristic_emotional_tone(request.message)
        distortions = _detect_distortions(request.message)
        crisis = _heuristic_crisis_level(request.message)
        user_msg = {
            "id": _new_message_id(),
            "role": "user",
            "content": request.message,
            "timestamp": _now_iso(),
            "emotional_tone": tone,
            "detected_distortions": distortions,
            "suggested_interventions": [],
        }
        if crisis is CrisisLevel.SEVERE:
            reply = crisis_reply(request.region)
        elif crisis is CrisisLevel.HIGH:
            reply = (
                "I hear how heavy this feels. If it ever becomes unbearable, you can talk to "
                f"someone at any time: {DIRECTORY['url']}"
            )
        else:
            reply = "I hear you. Let's explore that feeling together."
        assistant_msg = {
            "id": _new_message_id(),
            "role": "assistant",
            "content": reply,
            "timestamp": _now_iso(),
            "emotional_tone": "supportive",
            "detected_distortions": [],
            "suggested_interventions": ["box_breathing", "thought_record"],
        }
        session["messages"].append(user_msg)
        session["messages"].append(assistant_msg)
        session["emotional_trajectory"].append({"timestamp": user_msg["timestamp"], "tone": tone})
        if crisis != CrisisLevel.NONE:
            session["crisis_level"] = crisis.value
        store.save_session(session)
        store.record_audit("therapy.session.message", user_id, "therapy_session", session_id)
    answer = {
        "session_id": session_id,
        "user_message": _serialise_message(user_msg),
        "assistant_message": _serialise_message(assistant_msg),
        "crisis_level": session["crisis_level"],
    }
    if crisis is CrisisLevel.SEVERE:
        answer["crisis_support"] = crisis_support(request.region)
    return answer


@router.post("/session/{session_id}/end")
def end_therapy_session(
    session_id: str,
    request: EndSessionRequest,
    user_id: str = Depends(get_current_user_id),
    store: ORMTherapyCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """End the caller's open session."""
    with _LOCK:
        session = _require_owned_session(store, session_id, user_id)
        if session["ended_at"] is not None:
            raise HTTPException(400, "Session already ended")
        session["ended_at"] = _now_iso()
        session["phase"] = SessionPhase.CLOSURE.value
        session["notes"] = request.notes or ""
        store.save_session(session)
        store.record_audit("therapy.session.end", user_id, "therapy_session", session_id)
    return {
        "session_id": session_id,
        "ended_at": session["ended_at"],
        "message_count": len(session["messages"]),
        "summary": "Session closed. Thank you for showing up for yourself today.",
        "crisis_level": session["crisis_level"],
    }


@router.get("/session/{session_id}")
def get_therapy_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMTherapyCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Return the caller's session."""
    with _LOCK:
        session = _require_owned_session(store, session_id, user_id)
        return _basic_session_view(session)


@router.get("/session/{session_id}/messages")
def get_session_messages(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMTherapyCompatStore = Depends(_engine),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    """Return a page of the caller's session messages."""
    with _LOCK:
        session = _require_owned_session(store, session_id, user_id)
        slice_msgs = session["messages"][offset : offset + limit]
        serialised = [_serialise_message(m) for m in slice_msgs]
    return {
        "session_id": session_id,
        "total_messages": len(session["messages"]),
        "offset": offset,
        "limit": limit,
        "messages": serialised,
    }


# -----------------------------------------------------------------------------
# Emotional analysis
# -----------------------------------------------------------------------------


def _analyse_text_payload(text: str) -> dict[str, Any]:
    return {
        "tone": _heuristic_emotional_tone(text),
        "distortions": _detect_distortions(text),
        "valence": 0.0 if _heuristic_emotional_tone(text) == "neutral" else 0.5,
    }


@router.post("/analyze/text")
def analyze_emotional_text(
    request: EmotionalAnalysisRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Return the word-list tone and distortion cues of a text.

    Biometrics sent with the text are readings and need the biometric choice.
    """
    if request.biometrics:
        require_biometric_choice(user_id)
    analysis = _analyse_text_payload(request.text)
    if request.biometrics:
        analysis["biometrics"] = request.biometrics
    return {"analysis": analysis, "timestamp": _now_iso()}


@router.post("/analyze/biometric-fusion")
def analyze_with_biometrics(
    request: EmotionalAnalysisRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Return the word-list analysis with the supplied biometrics echoed back.

    The biometrics are readings and need the biometric choice.
    """
    if not request.biometrics:
        raise HTTPException(400, "Biometric data required for this endpoint")
    require_biometric_choice(user_id)
    analysis = _analyse_text_payload(request.text)
    analysis["biometrics"] = request.biometrics
    return {
        "analysis": analysis,
        "biometrics_included": True,
        "timestamp": _now_iso(),
    }


# -----------------------------------------------------------------------------
# Interventions / exercises
# -----------------------------------------------------------------------------


@router.post("/interventions/recommend")
def recommend_interventions(
    request: InterventionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Check personal input before selecting exercises by framework alone."""
    if request.emotional_state or request.context:
        require_biometric_choice(user_id)
    framework = _parse_framework(request.framework)
    matches = [ex for ex in _EXERCISES if ex["framework"] == framework.value]
    if not matches:
        matches = list(_EXERCISES[:2])
    return {
        "user_id": user_id,
        "framework": framework.value,
        "recommendations": matches[:3],
        "timestamp": _now_iso(),
    }


# Static /exercises/categories registered BEFORE dynamic
# /exercises/{exercise_id} so the literal matches first. The standalone
# source declares them in the opposite order which makes
# /exercises/categories unreachable upstream — we deliberately diverge
# to honour the contract intent.
@router.get("/exercises/categories")
def list_exercise_categories() -> dict[str, Any]:
    """Return the exercise categories."""
    categories = sorted({ex["category"] for ex in _EXERCISES})
    return {"categories": categories, "total": len(categories)}


@router.get("/exercises")
def list_exercises(
    framework: str | None = Query(None),
    category: str | None = Query(None),
) -> dict[str, Any]:
    """Return exercises, optionally of one framework and category."""
    items = list(_EXERCISES)
    if framework:
        try:
            framework_enum = TherapyFrameworkEnum(framework)
        except ValueError as exc:
            raise HTTPException(400, "Invalid framework") from exc
        items = [ex for ex in items if ex["framework"] == framework_enum.value]
    if category:
        items = [ex for ex in items if ex["category"] == category]
    return {
        "exercises": items,
        "total": len(items),
        "filters": {"framework": framework, "category": category},
    }


@router.get("/exercises/{exercise_id}")
def get_exercise(exercise_id: str) -> dict[str, Any]:
    """Return one exercise."""
    for ex in _EXERCISES:
        if ex["id"] == exercise_id:
            return ex
    raise HTTPException(404, f"Exercise {exercise_id} not found")


# -----------------------------------------------------------------------------
# Content generation
# -----------------------------------------------------------------------------


@router.post("/content/affirmation")
def generate_affirmation(request: AffirmationRequest) -> dict[str, Any]:
    """Return the template affirmation the context seed selects."""
    pool = _AFFIRMATION_TEMPLATES.get(request.category)
    if not pool:
        raise HTTPException(404, "Affirmation category not found")
    seed = str((request.context or {}).get("seed", "default"))
    pick_index = sum(ord(c) for c in seed) % len(pool)
    return {
        "category": request.category,
        "affirmation": pool[pick_index],
        "context": request.context or {},
    }


@router.get("/content/affirmation/categories")
def list_affirmation_categories() -> dict[str, Any]:
    """Return the affirmation categories."""
    categories = list(_AFFIRMATION_TEMPLATES.keys())
    return {"categories": categories, "total": len(categories)}


@router.post("/content/journaling-prompt")
def generate_journaling_prompt(
    request: JournalingPromptRequest,
) -> dict[str, Any]:
    """Return the first prompt of a category not used before."""
    pool = _JOURNALING_PROMPTS.get(request.category)
    if not pool:
        raise HTTPException(404, "Journaling category not found")
    avoid = set(request.previous_entries or [])
    candidates = [p for p in pool if p not in avoid] or pool
    return {"category": request.category, "prompt": candidates[0]}


@router.get("/content/journaling-prompt/categories")
def list_journaling_categories() -> dict[str, Any]:
    """Return the journaling categories."""
    categories = list(_JOURNALING_PROMPTS.keys())
    return {"categories": categories, "total": len(categories)}


@router.post("/content/meditation-script")
def generate_meditation_script(
    request: MeditationScriptRequest,
) -> dict[str, Any]:
    """Return the meditation script of a theme."""
    script = _MEDITATION_SCRIPTS.get(request.theme)
    if not script:
        raise HTTPException(404, "Meditation theme not found")
    body = script["script"]
    if request.user_name:
        body = body.replace("Find a comfortable", f"{request.user_name}, find a comfortable")
    return {
        "theme": request.theme,
        "title": script["title"],
        "duration_minutes": request.duration_minutes,
        "script": body,
    }


@router.get("/content/meditation-script/themes")
def list_meditation_themes() -> dict[str, Any]:
    """Return the meditation themes."""
    themes = list(_MEDITATION_SCRIPTS.keys())
    return {
        "themes": themes,
        "total": len(themes),
        "details": [
            {
                "theme": t,
                "title": s["title"],
                "duration_minutes": s["duration_minutes"],
            }
            for t, s in _MEDITATION_SCRIPTS.items()
        ],
    }


@router.post("/content/cognitive-reframe")
def generate_cognitive_reframe(
    request: CognitiveReframeRequest,
) -> dict[str, Any]:
    """Return reframe questions for a thought and its distortions."""
    detected = request.distortions or _detect_distortions(request.thought)
    return {
        "original_thought": request.thought,
        "detected_distortions": detected,
        "reframes": [
            "Could there be another way to look at this?",
            "What evidence do I have that this is true?",
            "What would I tell a friend who said this?",
        ],
    }


@router.get("/content/cognitive-distortions")
def list_cognitive_distortions() -> dict[str, Any]:
    """Return the distortions with their cue phrases."""
    distortions = [
        {
            "id": dist_id,
            "name": dist["name"],
            "description": dist["description"],
            "keywords": dist["keywords"],
        }
        for dist_id, dist in _COGNITIVE_DISTORTIONS.items()
    ]
    return {"distortions": distortions, "total": len(distortions)}


# -----------------------------------------------------------------------------
# Outcome assessments
# -----------------------------------------------------------------------------


@router.get("/assessments")
def list_assessments() -> dict[str, Any]:
    """Return the questionnaires offered on this surface."""
    assessments = [
        {
            "id": m["id"],
            "name": m["name"],
            "measures": m["measures"],
            "question_count": len(m["questions"]),
        }
        for m in _ASSESSMENTS.values()
    ]
    return {"assessments": assessments, "total": len(assessments)}


@router.get("/assessments/{measure_id}")
def get_assessment(measure_id: str) -> dict[str, Any]:
    """Return one questionnaire in the compatibility shape."""
    measure = _ASSESSMENTS.get(measure_id)
    if measure is None:
        raise HTTPException(404, f"Assessment {measure_id} not found")
    return measure


@router.post("/assessments/{measure_id}/score")
def score_assessment(
    measure_id: str,
    request: AssessmentResponseRequest,
    user_id: str = Depends(get_current_user_id),
    store: ORMTherapyCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Score and store the caller's answers by the questionnaire's published rules."""
    require_biometric_choice(user_id)
    measure = _QUESTIONNAIRES.get(measure_id)
    if measure is None:
        raise HTTPException(400, f"Assessment {measure_id} not found")
    try:
        scored = score_responses(measure, request.responses)
    except ResponseError as exc:
        raise HTTPException(400, str(exc)) from None
    record: dict[str, Any] = {
        "measure_id": measure_id,
        "user_id": user_id,
        "score": scored["score"],
        "severity": scored["band"],
        "safety_flags": scored["safety_flags"],
        "timestamp": _now_iso(),
    }
    with _LOCK:
        reserve_reports(store, user_id)
        require_biometric_choice(user_id)
        profile = _load_or_create_profile(store, user_id)
        profile.setdefault("assessment_history", []).append(record)
        store.save_profile(profile)
        store.record_audit("therapy.assessment.score", user_id, "therapy_assessment", measure_id)
    if scored["safety_flags"]:
        return {**record, "crisis_support": crisis_support()}
    return record


@router.get("/assessments/{measure_id}/progress/{path_user_id}")
def get_assessment_progress(
    measure_id: str,
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMTherapyCompatStore = Depends(_engine),
) -> dict[str, Any]:
    # Assessment history is private clinical data; serve the token user's own.
    """Return the caller's stored results of a questionnaire."""
    del path_user_id
    with _LOCK:
        require_biometric_choice(user_id)
        profile = store.get_profile(user_id)
    if profile is None:
        return {"user_id": user_id, "measure_id": measure_id, "history": []}
    history = [h for h in profile.get("assessment_history", []) if h["measure_id"] == measure_id]
    return {"user_id": user_id, "measure_id": measure_id, "history": history}


# -----------------------------------------------------------------------------
# User profile
# -----------------------------------------------------------------------------


def _serialise_profile_summary(profile: dict[str, Any]) -> dict[str, Any]:
    return {
        "user_id": profile["user_id"],
        "created_at": profile["created_at"],
        "preferred_framework": profile["preferred_framework"],
        "presenting_concerns": profile["presenting_concerns"],
        "goals": profile["goals"],
        "strengths": profile["strengths"],
        "coping_strategies": profile["coping_strategies"],
        "triggers": profile["triggers"],
        "session_count": len(profile["session_history"]),
        "favorite_exercises": profile["favorite_exercises"],
        "has_crisis_plan": bool(profile.get("crisis_plan")),
    }


@router.get("/profile/{path_user_id}")
def get_user_therapy_profile(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMTherapyCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Return the caller's profile summary."""
    del path_user_id
    with _LOCK:
        profile = _require_profile(store, user_id)
        return _serialise_profile_summary(profile)


def _apply_profile_update(profile: dict[str, Any], request: UserProfileUpdate) -> None:
    if request.preferred_framework is not None:
        profile["preferred_framework"] = _parse_framework(request.preferred_framework).value
    for field in (
        "presenting_concerns",
        "goals",
        "strengths",
        "coping_strategies",
        "triggers",
    ):
        value = getattr(request, field)
        if value is not None:
            profile[field] = list(value)


@router.put("/profile/{path_user_id}")
def update_user_therapy_profile(
    path_user_id: str,
    request: UserProfileUpdate,
    user_id: str = Depends(get_current_user_id),
    store: ORMTherapyCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Replace the supplied fields of the caller's profile."""
    del path_user_id
    with _LOCK:
        reserve_reports(store, user_id)
        profile = _require_profile(store, user_id)
        _apply_profile_update(profile, request)
        store.save_profile(profile)
        store.record_audit("therapy.profile.update", user_id, "therapy_profile", user_id)
    return {"user_id": user_id, "updated": True, "timestamp": _now_iso()}


@router.get("/profile/{path_user_id}/sessions")
def get_user_session_history(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMTherapyCompatStore = Depends(_engine),
    limit: int = Query(10, ge=1, le=100),
) -> dict[str, Any]:
    """Return the caller's latest sessions."""
    del path_user_id
    with _LOCK:
        profile = _require_profile(store, user_id)
        session_ids = profile["session_history"][-limit:]
        sessions = []
        for sid in session_ids:
            session = store.get_owned_session(sid, user_id)
            if session:
                sessions.append(
                    {
                        "session_id": session["id"],
                        "framework": session["framework"],
                        "started_at": session["started_at"],
                        "ended_at": session["ended_at"],
                        "message_count": len(session["messages"]),
                        "crisis_level": session["crisis_level"],
                    }
                )
    return {
        "user_id": user_id,
        "total_sessions": len(profile["session_history"]),
        "sessions": sessions,
    }


# -----------------------------------------------------------------------------
# Mood tracking
# -----------------------------------------------------------------------------


@router.post("/mood/entry")
def create_mood_entry(
    request: MoodEntryRequest,
    user_id: str = Depends(get_current_user_id),
    store: ORMTherapyCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Record a mood entry for the caller."""
    with _LOCK:
        reserve_reports(store, user_id)
        require_biometric_choice(user_id)
        profile = _load_or_create_profile(store, user_id)
        entry = {
            "timestamp": _now_iso(),
            "mood_rating": request.mood_rating,
            "energy_rating": request.energy_rating,
            "anxiety_rating": request.anxiety_rating,
            "notes": request.notes,
            "activities": request.activities,
            "sleep_hours": request.sleep_hours,
        }
        profile["mood_entries"].append(entry)
        store.save_profile(profile)
        store.record_audit("therapy.mood.entry", user_id, "therapy_profile", user_id)
    return {
        "user_id": user_id,
        "entry": entry,
        "total_entries": len(profile["mood_entries"]),
    }


@router.get("/mood/entries/{path_user_id}")
def get_mood_entries(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMTherapyCompatStore = Depends(_engine),
    limit: int = Query(30, ge=1, le=365),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    """Return a page of the caller's mood entries, newest first."""
    del path_user_id
    with _LOCK:
        require_biometric_choice(user_id)
        profile = store.get_profile(user_id)
    if profile is None:
        return {
            "user_id": user_id,
            "total_entries": 0,
            "entries": [],
            "limit": limit,
            "offset": offset,
        }
    entries = profile["mood_entries"]
    window = entries[-(offset + limit) : -offset] if offset else entries[-limit:]
    return {
        "user_id": user_id,
        "total_entries": len(entries),
        "entries": list(reversed(window)),
        "limit": limit,
        "offset": offset,
    }


def _mood_averages(entries: list[dict[str, Any]]) -> dict[str, float | None]:
    def avg(field: str) -> float | None:
        vals = [float(e[field]) for e in entries if e.get(field) is not None]
        if not vals:
            return None
        return round(sum(vals) / len(vals), 2)

    return {
        "mood": avg("mood_rating"),
        "energy": avg("energy_rating"),
        "anxiety": avg("anxiety_rating"),
        "sleep_hours": avg("sleep_hours"),
    }


@router.get("/mood/summary/{path_user_id}")
def get_mood_summary(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMTherapyCompatStore = Depends(_engine),
    days: int = Query(7, ge=1, le=90),
) -> dict[str, Any]:
    """Return averages of the caller's recent mood entries."""
    del path_user_id
    with _LOCK:
        require_biometric_choice(user_id)
        profile = store.get_profile(user_id)
    if profile is None or not profile["mood_entries"]:
        return {
            "user_id": user_id,
            "days": days,
            "entries_count": 0,
            "message": "No mood entries found",
        }
    cutoff = _now() - timedelta(days=days)
    recent = [e for e in profile["mood_entries"] if datetime.fromisoformat(e["timestamp"]) > cutoff]
    if not recent:
        return {
            "user_id": user_id,
            "days": days,
            "entries_count": 0,
            "message": f"No entries in last {days} days",
        }
    averages = _mood_averages(recent)
    improving = len(recent) > 1 and recent[-1]["mood_rating"] > recent[0]["mood_rating"]
    return {
        "user_id": user_id,
        "days": days,
        "entries_count": len(recent),
        "averages": averages,
        "trends": {"mood_improving": improving},
        "first_entry": recent[0]["timestamp"],
        "last_entry": recent[-1]["timestamp"],
    }


# -----------------------------------------------------------------------------
# Frameworks & crisis resources
# -----------------------------------------------------------------------------


@router.get("/frameworks")
def list_therapy_frameworks() -> dict[str, Any]:
    """Return the framework catalogue."""
    return {
        "frameworks": _FRAMEWORKS_CATALOGUE,
        "total": len(_FRAMEWORKS_CATALOGUE),
    }


@router.get("/crisis-resources")
def get_crisis_resources() -> dict[str, Any]:
    """Return the verified crisis contacts, the directory and safety-plan components."""
    return _crisis_resources()
