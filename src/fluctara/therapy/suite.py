# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Therapy Suite
"""Therapy suite — scripted CBT/ACT/DBT sessions, word-list text analysis, questionnaires, mood.

Persistence
-----------
The stateful components compose
:class:`~fluctara.db.persistent.PersistentEngineMixin` (engine ``"therapy"``),
so a mental-health conversation survives a restart; without a database session
the mixin falls back to an in-memory store. Entity model:

- ``session`` — one row per therapy session (messages, emotional trajectory,
  crisis level), owner on the ``GenericStore.user_id`` column and mirrored in
  the payload; message processing runs the whole analyse-append-advance step
  inside the atomic ``_mutate``, so two concurrent messages cannot lose one.
- ``profile`` — one row per user (preferences, goals, mood entries); mood
  logging appends under ``_mutate``.
- ``outcome`` — one row per user holding the scored standardised assessments
  (:class:`OutcomeScorer`); appends under ``_mutate``.

The analyzer, intervention recommender and content generator are stateless
and hold nothing. Nothing here is a language model: replies are templates, text
analysis is word lists, self-harm language is recognised by
:func:`fluctara.wellness.crisis_support.mentions_self_harm` and answered with verified
crisis contacts, and questionnaires are scored by
:mod:`fluctara.wellness.questionnaires`.
"""

from __future__ import annotations

import statistics
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.wellness.crisis_support import crisis_reply, crisis_support, mentions_self_harm
from fluctara.wellness.distortion_cues import possible_distortions
from fluctara.wellness.questionnaires.catalogue import ScoreDirection, questionnaire
from fluctara.wellness.questionnaires.scoring import (
    ResponseError,
    require_available,
    score_responses,
)


class TherapyFramework(StrEnum):
    """Therapeutic approach a session's scripted replies and exercises follow."""

    CBT = "cbt"
    ACT = "act"
    DBT = "dbt"
    MI = "mi"
    MBCT = "mbct"
    SOLUTION_FOCUSED = "solution_focused"


class EmotionalState(StrEnum):
    """Coarse emotional state used to narrow exercise recommendations."""

    VERY_LOW = "very_low"
    LOW = "low"
    NEUTRAL = "neutral"
    GOOD = "good"
    EXCELLENT = "excellent"


class ConversationPhase(StrEnum):
    """Stage of a scripted session; each message advances one stage."""

    GREETING = "greeting"
    CHECK_IN = "check_in"
    EXPLORATION = "exploration"
    INTERVENTION = "intervention"
    SKILL_PRACTICE = "skill_practice"
    REFLECTION = "reflection"
    CLOSING = "closing"


class CrisisLevel(StrEnum):
    """Crisis level recorded on a session."""

    NONE = "none"
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    CRITICAL = "critical"


_POSITIVE_WORDS = frozenset(
    {
        "happy",
        "joy",
        "great",
        "wonderful",
        "love",
        "calm",
        "peaceful",
        "content",
        "grateful",
        "hopeful",
        "excited",
        "confident",
        "proud",
    }
)
_NEGATIVE_WORDS = frozenset(
    {
        "sad",
        "depressed",
        "hopeless",
        "worthless",
        "hate",
        "terrible",
        "awful",
        "miserable",
        "broken",
        "empty",
        "lost",
        "fail",
    }
)
_STRESS_WORDS = frozenset(
    {
        "overwhelmed",
        "stressed",
        "pressure",
        "deadline",
        "burden",
        "exhausted",
        "drained",
        "tense",
        "anxious",
        "nervous",
        "worried",
    }
)


@dataclass
class TherapyMessage:
    """One message in a session."""

    id: str
    session_id: str
    role: str
    content: str
    timestamp: str
    emotional_tone: str = "neutral"
    detected_distortions: list[str] = field(default_factory=list)


@dataclass
class TherapySession:
    """One scripted session with its messages and recorded tones."""

    id: str
    user_id: str
    framework: str
    phase: str
    started_at: str
    ended_at: str | None
    messages: list[TherapyMessage] = field(default_factory=list)
    emotional_trajectory: list[str] = field(default_factory=list)
    crisis_level: str = CrisisLevel.NONE
    interventions_used: list[str] = field(default_factory=list)


@dataclass
class UserTherapyProfile:
    """An account's therapy preferences, goals and mood entries."""

    user_id: str
    preferred_framework: str = TherapyFramework.CBT
    presenting_concerns: list[str] = field(default_factory=list)
    goals: list[str] = field(default_factory=list)
    strengths: list[str] = field(default_factory=list)
    coping_strategies: list[str] = field(default_factory=list)
    session_count: int = 0
    mood_entries: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class TherapeuticExercise:
    """A guided exercise drawn from a therapeutic approach."""

    id: str
    name: str
    description: str
    framework: str
    category: str
    steps: list[str]
    duration_minutes: int


_EXERCISES: list[TherapeuticExercise] = [
    TherapeuticExercise(
        "cbt_thought_record",
        "Thought Record",
        "Identify and challenge automatic thoughts.",
        TherapyFramework.CBT,
        "cognitive",
        [
            "Write the situation",
            "Record automatic thought",
            "Identify emotions and intensity",
            "Find evidence for/against",
            "Write balanced thought",
            "Re-rate emotion",
        ],
        20,
    ),
    TherapeuticExercise(
        "cbt_behavioral_activation",
        "Behavioral Activation",
        "Schedule rewarding activities to break avoidance cycles.",
        TherapyFramework.CBT,
        "behavioral",
        [
            "List activities that used to bring pleasure",
            "Rate each for difficulty and mood boost",
            "Schedule smallest step this week",
            "Complete and record actual mood",
        ],
        15,
    ),
    TherapeuticExercise(
        "cbt_cognitive_restructuring",
        "Cognitive Restructuring",
        "Replace distorted thinking patterns with balanced ones.",
        TherapyFramework.CBT,
        "cognitive",
        [
            "Name the distortion",
            "Generate alternative perspective",
            "Test the alternative with evidence",
            "Adopt the most realistic view",
        ],
        20,
    ),
    TherapeuticExercise(
        "act_values_clarification",
        "Values Clarification",
        "Identify what matters most across life domains.",
        TherapyFramework.ACT,
        "acceptance",
        [
            "List ten life domains",
            "Rate current alignment 0-10",
            "Write two sentences on each valued direction",
            "Choose one committed action this week",
        ],
        30,
    ),
    TherapeuticExercise(
        "act_defusion",
        "Cognitive Defusion",
        "Create distance from unhelpful thoughts.",
        TherapyFramework.ACT,
        "acceptance",
        [
            "Notice the thought",
            "Say 'I notice I'm having the thought that…'",
            "Observe the thought like a passing cloud",
            "Return attention to the present",
        ],
        10,
    ),
    TherapeuticExercise(
        "dbt_wise_mind",
        "Wise Mind",
        "Access the intersection of emotion and reason.",
        TherapyFramework.DBT,
        "mindfulness",
        [
            "Sit comfortably and breathe",
            "Identify the emotional mind perspective",
            "Identify the rational mind perspective",
            "Ask: what would wise mind say?",
            "Trust the quiet knowing",
        ],
        10,
    ),
    TherapeuticExercise(
        "dbt_distress_tolerance",
        "TIPP Distress Tolerance",
        "Rapidly reduce emotional intensity.",
        TherapyFramework.DBT,
        "distress_tolerance",
        [
            "Temperature: cold water on face",
            "Intense exercise for 20 minutes",
            "Paced breathing: exhale longer than inhale",
            "Paired muscle relaxation",
        ],
        25,
    ),
    TherapeuticExercise(
        "mi_change_talk",
        "Eliciting Change Talk",
        "Explore personal motivations for change.",
        TherapyFramework.MI,
        "motivation",
        [
            "Ask: what concerns you about current behavior?",
            "Ask: how important is change on 0-10?",
            "Explore reasons above the midpoint",
            "Ask: what would change look like?",
        ],
        20,
    ),
    TherapeuticExercise(
        "mbct_body_scan",
        "Body Scan",
        "Non-judgmental attention to body sensations.",
        TherapyFramework.MBCT,
        "mindfulness",
        [
            "Lie down or sit comfortably",
            "Bring attention to feet",
            "Slowly move attention up the body",
            "Note sensations without judgment",
            "End with whole-body awareness",
        ],
        20,
    ),
    TherapeuticExercise(
        "sf_miracle_question",
        "Miracle Question",
        "Envision the preferred future to identify goals.",
        TherapyFramework.SOLUTION_FOCUSED,
        "goal_setting",
        [
            "Suppose a miracle happened tonight while you slept",
            "The problem is solved — what's different?",
            "What would you notice first?",
            "What small step moves toward that today?",
        ],
        15,
    ),
]


class EmotionalAnalyzer:
    """Word-list analysis of a message: valence, arousal, tone, distortion cues, self-harm."""

    def analyze_text(self, text: str) -> dict[str, Any]:
        """Return the word-list analysis of ``text``; ``crisis_indicated`` is the self-harm rule."""
        lower = text.lower()
        words = set(lower.split())

        pos = len(words & _POSITIVE_WORDS)
        neg = len(words & _NEGATIVE_WORDS)
        stress = len(words & _STRESS_WORDS)
        crisis = mentions_self_harm(text)

        valence = (pos - neg) / max(pos + neg, 1) if (pos + neg) > 0 else 0.0
        arousal = min((stress + neg) / max(len(words), 1) * 10, 1.0)

        if crisis:
            dominant = "crisis"
        elif neg > pos:
            dominant = "negative"
        elif stress > 0:
            dominant = "stressed"
        elif pos > neg:
            dominant = "positive"
        else:
            dominant = "neutral"

        distortions = possible_distortions(text)

        return {
            "valence": round(valence, 3),
            "arousal": round(arousal, 3),
            "dominant_emotion": dominant,
            "distortions": distortions,
            "crisis_indicated": crisis,
        }


class InterventionRecommender:
    """Recommends therapeutic exercises for an emotional state within a framework."""

    def recommend(
        self,
        user_id: str,
        emotional_state: str,
        framework: str,
        context: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return up to four exercises of ``framework``; only regulation ones for a low state."""
        matches = [e for e in _EXERCISES if e.framework == framework]
        if emotional_state in (EmotionalState.VERY_LOW, EmotionalState.LOW):
            matches = [
                e
                for e in matches
                if e.category in ("distress_tolerance", "mindfulness", "behavioral")
            ]
        return [asdict(e) for e in matches[:4]]


class ContentGenerator:
    """Template affirmations, journaling prompts, meditation scripts and reframe prompts."""

    _AFFIRMATIONS: dict[str, list[str]] = {
        "self_worth": [
            "I am enough exactly as I am.",
            "My value is not determined by my productivity.",
            "I deserve care and compassion.",
        ],
        "resilience": [
            "I have survived difficult things before.",
            "Each challenge builds my strength.",
            "I am capable of growth.",
        ],
        "calm": [
            "I can find stillness within uncertainty.",
            "My breath is always available as an anchor.",
            "I choose to return to the present.",
        ],
    }
    _JOURNAL_PROMPTS: dict[str, list[str]] = {
        "gratitude": [
            "List three small things that went well today.",
            "Who helped you this week and how?",
            "What does your body allow you to do that you appreciate?",
        ],
        "self_compassion": [
            "How would you speak to a close friend in your situation?",
            "What does your inner critic say, and what does wise self reply?",
        ],
        "values": [
            "What matters most to you right now and why?",
            "When did you last act in line with your deepest values?",
        ],
    }

    def generate_affirmation(self, category: str, context: str | None = None) -> dict[str, str]:
        """Return a random affirmation of ``category`` (self-worth when unknown)."""
        pool = self._AFFIRMATIONS.get(category, self._AFFIRMATIONS["self_worth"])
        import random

        return {"category": category, "affirmation": random.choice(pool)}

    def generate_journaling_prompt(self, category: str) -> dict[str, str]:
        """Return a random journaling prompt of ``category`` (gratitude when unknown)."""
        pool = self._JOURNAL_PROMPTS.get(category, self._JOURNAL_PROMPTS["gratitude"])
        import random

        return {"category": category, "prompt": random.choice(pool)}

    def generate_meditation_script(self, theme: str, duration: int) -> dict[str, Any]:
        """Return the script of ``theme`` (breath when unknown) for ``duration`` minutes."""
        scripts = {
            "breath": (
                f"Settle into a comfortable position. For the next"
                f" {duration} minutes, bring your attention to the"
                " natural rhythm of your breath. Notice the"
                " inhale\u2026 pause\u2026 exhale. When your mind"
                " wanders \u2014 and it will \u2014 gently return"
                " without judgment."
            ),
            "body_scan": (
                f"Over the next {duration} minutes, slowly move"
                " your awareness through your body from feet to"
                " crown. Notice sensation without needing to"
                " change anything. Simply observe."
            ),
            "loving_kindness": (
                f"For {duration} minutes, silently repeat: 'May I"
                " be safe. May I be healthy. May I be at ease.'"
                " Then extend the same wish to someone you love,"
                " then to all beings."
            ),
        }
        return {
            "theme": theme,
            "duration_minutes": duration,
            "script": scripts.get(theme, scripts["breath"]),
        }

    def generate_cognitive_reframe(self, thought: str, distortions: list[str]) -> dict[str, Any]:
        """Return reframe prompts for the named distortions, or a general prompt."""
        reframes = {
            "all_or_nothing": "Consider what a middle-ground version of this situation looks like.",
            "catastrophizing": "What is the realistic most likely outcome, not the worst case?",
            "mind_reading": "What evidence do you actually have for what they think?",
            "should_statements": (
                "What would a flexible, self-compassionate preference look like instead?"
            ),
            "emotional_reasoning": "What would you think if you weren't feeling this way?",
            "personalization": "What other factors contributed to this outcome?",
        }
        suggestions = [reframes[d] for d in distortions if d in reframes]
        return {
            "original_thought": thought,
            "distortions": distortions,
            "reframe_prompts": suggestions
            or ["What is an alternative, more balanced way to view this?"],
        }


class OutcomeScorer(PersistentEngineMixin):
    """Scores standardised outcome measures and reports progress trends.

    Scored assessments persist as one ``outcome`` row per user (engine
    ``"therapy"``); the measure catalogue itself is static.
    """

    _engine_name = "therapy"

    _seal_at_rest = True

    """These rows describe a person's body or mind; they are sealed at rest."""

    def __init__(self, db: Session | None = None) -> None:
        """Bind to ``db``, or keep state in memory when no session is given."""
        self._init_persistent(db)

    def get_assessment(self, measure_id: str) -> dict[str, Any]:
        """Return the definition of questionnaire ``measure_id``.

        Raises
        ------
        KeyError
            If no questionnaire has that identifier.
        """
        return questionnaire(measure_id).definition()

    def score_assessment(
        self,
        measure_id: str,
        responses: list[int],
        user_id: str,
        *,
        before_write: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        """Score one response set for ``user_id`` and store it.

        A result with a safety flag carries ``crisis_support``. The HTTP
        caller rechecks consent in ``before_write`` on each persistence attempt.

        Raises
        ------
        KeyError
            If no questionnaire has that identifier.
        QuestionnaireUnavailableError
            If Fluctara may not use the questionnaire.
        ResponseError
            If the responses do not fit it; nothing is stored.
        """
        measure = questionnaire(measure_id)
        require_available(measure)
        result = score_responses(measure, responses)
        record = {
            "measure_id": measure_id,
            "score": result["score"],
            "band": result["band"],
            "severity": result["severity"],
            "responses": result["responses"],
            "safety_flags": result["safety_flags"],
            "date": datetime.now(UTC).isoformat(),
        }

        def _append(data: dict[str, Any]) -> dict[str, Any]:
            """Check permission again after any optimistic write conflict."""
            if before_write is not None:
                before_write()
            data["records"].append(record)
            return data

        self._mutate(
            "outcome",
            user_id,
            _append,
            user_id=user_id,
            create_default=lambda: {"records": []},
        )
        answer = {
            **record,
            "item_scores": result["item_scores"],
            "bands_basis": result["bands_basis"],
        }
        if result["safety_flags"]:
            answer["crisis_support"] = crisis_support()
        return answer

    def get_progress(self, user_id: str, measure_id: str) -> dict[str, Any]:
        """Return the user's results for ``measure_id``, rescored by the current rules.

        Stored responses are scored again, so results recorded before a scoring correction
        read correctly; records whose responses no longer fit the questionnaire are left out
        and counted in ``excluded_records``.

        Raises
        ------
        KeyError
            If no questionnaire has that identifier.
        """
        measure = questionnaire(measure_id)
        row = self._load("outcome", user_id)
        records = row["records"] if row is not None else []
        entries: list[dict[str, Any]] = []
        excluded = 0
        for stored in (r for r in records if r["measure_id"] == measure_id):
            try:
                scored = score_responses(measure, stored.get("responses", []))
            except ResponseError:
                excluded += 1
                continue
            entries.append(
                {
                    "score": scored["score"],
                    "band": scored["band"],
                    "severity": scored["severity"],
                    "date": stored["date"],
                }
            )
        if len(entries) < 2:
            return {"entries": entries, "trend": "insufficient_data", "excluded_records": excluded}
        delta = entries[-1]["score"] - entries[0]["score"]
        if measure.direction is ScoreDirection.BETTER:
            trend = "improving" if delta > 0 else "declining" if delta < 0 else "stable"
        else:
            trend = "improving" if delta < 0 else "declining" if delta > 0 else "stable"
        return {"entries": entries, "trend": trend, "delta": delta, "excluded_records": excluded}


class TherapySuite(PersistentEngineMixin):
    """Facade over therapy sessions, profiles, emotional analysis, interventions, outcomes.

    Sessions and profiles persist in the ORM ``GenericStore`` (engine
    ``"therapy"``) — see the module docstring for the entity model; without a
    database session the mixin's in-memory fallback keeps the same behaviour.
    Since 2026-11-25 they are sealed at rest, like the ``OutcomeScorer`` rows of the
    same engine; rows stored earlier are sealed by ``fluctara ops phi-reseal``.
    """

    _engine_name = "therapy"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Bind to ``db``, or keep state in memory when no session is given."""
        self._init_persistent(db)
        self._analyzer = EmotionalAnalyzer()
        self._interventions = InterventionRecommender()
        self._content = ContentGenerator()
        self._outcomes = OutcomeScorer(db=db)

    def _default_profile(self, user_id: str) -> dict[str, Any]:
        return asdict(UserTherapyProfile(user_id=user_id))

    def start_session(self, user_id: str, framework: str) -> dict[str, Any]:
        """Start a session for ``user_id`` with a greeting and count it on the profile."""
        session = TherapySession(
            id=uuid.uuid4().hex[:16],
            user_id=user_id,
            framework=framework,
            phase=ConversationPhase.GREETING,
            started_at=datetime.now(UTC).isoformat(),
            ended_at=None,
        )
        greeting = TherapyMessage(
            id=uuid.uuid4().hex[:12],
            session_id=session.id,
            role="assistant",
            content=(
                f"Welcome. Today we'll work using"
                f" {framework.upper()}."
                " How are you feeling right now?"
            ),
            timestamp=datetime.now(UTC).isoformat(),
        )
        session.messages.append(greeting)
        record = asdict(session)
        self._store("session", session.id, record, user_id=user_id)

        def _count(data: dict[str, Any]) -> dict[str, Any]:
            data["session_count"] += 1
            return data

        self._mutate(
            "profile",
            user_id,
            _count,
            user_id=user_id,
            create_default=lambda: self._default_profile(user_id),
        )
        return record

    def _owned_session(self, session_id: str, user_id: str) -> dict[str, Any]:
        """Resolve a session the caller owns, else raise ``KeyError``.

        The owner is matched on the ``GenericStore.user_id`` column, so a
        session belonging to another account is treated exactly like a
        missing one (``KeyError`` → 404 at the REST boundary) — a caller
        cannot distinguish "someone else's session" from "no such session";
        there is no existence oracle over another account's therapy history.
        """
        session = self._load_owned("session", session_id, user_id)
        if session is None:
            raise KeyError(session_id)
        return session

    def process_message(
        self, session_id: str, text: str, user_id: str, region: str | None = None
    ) -> dict[str, Any]:
        """Append a user message and the scripted reply, and advance the session phase.

        A message mentioning self-harm raises the session's crisis level and is answered with
        crisis contacts for ``region`` (ISO 3166-1 alpha-2), which the result also carries as
        ``crisis_support``.

        Raises
        ------
        KeyError
            If ``user_id`` owns no session ``session_id``.
        """
        self._owned_session(session_id, user_id)
        out: dict[str, Any] = {}

        def _converse(session: dict[str, Any]) -> dict[str, Any]:
            analysis = self._analyzer.analyze_text(text)
            user_msg = TherapyMessage(
                id=uuid.uuid4().hex[:12],
                session_id=session_id,
                role="user",
                content=text,
                timestamp=datetime.now(UTC).isoformat(),
                emotional_tone=analysis["dominant_emotion"],
                detected_distortions=analysis["distortions"],
            )
            session["messages"].append(asdict(user_msg))
            session["emotional_trajectory"].append(analysis["dominant_emotion"])

            if analysis["crisis_indicated"]:
                session["crisis_level"] = CrisisLevel.HIGH
                response_text = crisis_reply(region)
                out["crisis_support"] = crisis_support(region)
            elif analysis["dominant_emotion"] == "negative":
                exercises = self._interventions.recommend(
                    session["user_id"], EmotionalState.LOW, session["framework"]
                )
                ex = exercises[0] if exercises else {}
                response_text = (
                    "It sounds like things feel heavy. Let's try"
                    f" '{ex.get('name', 'a grounding exercise')}'"
                    f" — {ex.get('description', '')}."
                    " What feels most difficult right now?"
                )
                if ex:
                    session["interventions_used"].append(ex.get("id", ""))
            else:
                response_text = "Thank you for sharing that. What would you like to focus on today?"

            next_phases = {
                ConversationPhase.GREETING: ConversationPhase.CHECK_IN,
                ConversationPhase.CHECK_IN: ConversationPhase.EXPLORATION,
                ConversationPhase.EXPLORATION: ConversationPhase.INTERVENTION,
                ConversationPhase.INTERVENTION: ConversationPhase.SKILL_PRACTICE,
                ConversationPhase.SKILL_PRACTICE: ConversationPhase.REFLECTION,
                ConversationPhase.REFLECTION: ConversationPhase.CLOSING,
            }
            session["phase"] = next_phases.get(
                ConversationPhase(session["phase"]), ConversationPhase.CLOSING
            )

            assistant_msg = TherapyMessage(
                id=uuid.uuid4().hex[:12],
                session_id=session_id,
                role="assistant",
                content=response_text,
                timestamp=datetime.now(UTC).isoformat(),
            )
            session["messages"].append(asdict(assistant_msg))
            out["analysis"] = analysis
            out["response"] = asdict(assistant_msg)
            return session

        # The whole analyse-append-advance step runs under the session's
        # stripe lock, so two concurrent messages both land. Gate-then-mutate
        # is sound: session owners never change; a session vanishing between
        # the two folds into the same KeyError the gate raises.
        updated = self._mutate("session", session_id, _converse)
        if updated is None:
            raise KeyError(session_id)
        result = {
            "analysis": out["analysis"],
            "response": out["response"],
            "session_phase": updated["phase"],
            "crisis_level": updated["crisis_level"],
        }
        if "crisis_support" in out:
            result["crisis_support"] = out["crisis_support"]
        return result

    def end_session(self, session_id: str, user_id: str) -> dict[str, Any]:
        """Close the caller's session; ``KeyError`` when the caller owns none with that id."""
        self._owned_session(session_id, user_id)

        def _close(session: dict[str, Any]) -> dict[str, Any]:
            session["ended_at"] = datetime.now(UTC).isoformat()
            session["phase"] = ConversationPhase.CLOSING
            return session

        updated = self._mutate("session", session_id, _close)
        if updated is None:
            raise KeyError(session_id)
        return updated

    def get_session(self, session_id: str, user_id: str) -> dict[str, Any]:
        """Return the caller's session; ``KeyError`` when the caller owns none with that id."""
        return self._owned_session(session_id, user_id)

    def get_profile(self, user_id: str) -> dict[str, Any]:
        """Return the caller's profile, creating the empty one on first read."""
        return self._store_if_absent(
            "profile", user_id, self._default_profile(user_id), user_id=user_id
        )

    def update_profile(self, user_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        """Replace the profile fields named in ``updates`` and return the profile."""

        def _apply(data: dict[str, Any]) -> dict[str, Any]:
            for k, v in updates.items():
                if k in data:
                    data[k] = v
            return data

        updated = self._mutate(
            "profile",
            user_id,
            _apply,
            user_id=user_id,
            create_default=lambda: self._default_profile(user_id),
        )
        assert updated is not None  # create_default guarantees a persisted state
        return updated

    def log_mood(
        self,
        user_id: str,
        score: int,
        energy: int,
        anxiety: int,
        sleep_hours: float,
        *,
        before_write: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        """Record and return one entry with scores clamped to 1-10.

        Run the HTTP caller's consent check before each persistence attempt.
        """
        entry: dict[str, Any] = {
            "id": uuid.uuid4().hex[:12],
            "score": max(1, min(10, score)),
            "energy": max(1, min(10, energy)),
            "anxiety": max(1, min(10, anxiety)),
            "sleep_hours": sleep_hours,
            "timestamp": datetime.now(UTC).isoformat(),
        }

        def _append(data: dict[str, Any]) -> dict[str, Any]:
            """Check permission again after any optimistic write conflict."""
            if before_write is not None:
                before_write()
            data["mood_entries"].append(entry)
            return data

        self._mutate(
            "profile",
            user_id,
            _append,
            user_id=user_id,
            create_default=lambda: self._default_profile(user_id),
        )
        return entry

    def get_mood_entries(self, user_id: str, limit: int = 30) -> list[dict[str, Any]]:
        """Return the caller's latest ``limit`` mood entries, oldest first."""
        profile = self._load("profile", user_id)
        if profile is None:
            return []
        entries: list[dict[str, Any]] = profile["mood_entries"][-limit:]
        return entries

    def get_mood_summary(self, user_id: str, days: int = 7) -> dict[str, Any]:
        """Return averages of the caller's mood entries of the last ``days`` days."""
        profile = self._load("profile", user_id)
        if profile is None:
            return {"user_id": user_id, "period_days": days, "entries": 0}
        cutoff = (datetime.now(UTC) - timedelta(days=days)).isoformat()
        recent = [e for e in profile["mood_entries"] if e["timestamp"] >= cutoff]
        if not recent:
            return {"user_id": user_id, "period_days": days, "entries": 0}
        return {
            "user_id": user_id,
            "period_days": days,
            "entries": len(recent),
            "avg_score": round(statistics.mean(e["score"] for e in recent), 2),
            "avg_energy": round(statistics.mean(e["energy"] for e in recent), 2),
            "avg_anxiety": round(statistics.mean(e["anxiety"] for e in recent), 2),
            "avg_sleep_hours": round(statistics.mean(e["sleep_hours"] for e in recent), 2),
        }

    # Delegation to sub-systems
    @property
    def analyzer(self) -> EmotionalAnalyzer:
        """The word-list text analysis."""
        return self._analyzer

    @property
    def interventions(self) -> InterventionRecommender:
        """The exercise recommender."""
        return self._interventions

    @property
    def content(self) -> ContentGenerator:
        """The template content generator."""
        return self._content

    @property
    def outcomes(self) -> OutcomeScorer:
        """The questionnaire scorer."""
        return self._outcomes
