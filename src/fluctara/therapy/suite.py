# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Therapy Suite
"""AI therapy suite — CBT/ACT/DBT session management, emotional analysis, outcomes.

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
and hold nothing.
"""

from __future__ import annotations

import statistics
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class TherapyFramework(StrEnum):
    CBT = "cbt"
    ACT = "act"
    DBT = "dbt"
    MI = "mi"
    MBCT = "mbct"
    SOLUTION_FOCUSED = "solution_focused"


class EmotionalState(StrEnum):
    VERY_LOW = "very_low"
    LOW = "low"
    NEUTRAL = "neutral"
    GOOD = "good"
    EXCELLENT = "excellent"


class ConversationPhase(StrEnum):
    GREETING = "greeting"
    CHECK_IN = "check_in"
    EXPLORATION = "exploration"
    INTERVENTION = "intervention"
    SKILL_PRACTICE = "skill_practice"
    REFLECTION = "reflection"
    CLOSING = "closing"


class CrisisLevel(StrEnum):
    NONE = "none"
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    CRITICAL = "critical"


class OutcomeMeasure(StrEnum):
    PHQ9 = "phq9"
    GAD7 = "gad7"
    PCL5 = "pcl5"
    ISI = "isi"
    PSS10 = "pss10"
    WEMWBS = "wemwbs"


COGNITIVE_DISTORTIONS: dict[str, dict[str, str]] = {
    "all_or_nothing": {
        "description": "Seeing things in binary terms with no middle ground.",
        "example": "If I'm not perfect, I'm a total failure.",
    },
    "catastrophizing": {
        "description": "Predicting the worst-case outcome as inevitable.",
        "example": "I made a mistake — my career is over.",
    },
    "mind_reading": {
        "description": "Assuming knowledge of others' thoughts without evidence.",
        "example": "They didn't reply; they must hate me.",
    },
    "should_statements": {
        "description": "Rigid rules about how the world or self must operate.",
        "example": "I should always be productive.",
    },
    "emotional_reasoning": {
        "description": "Treating feelings as facts.",
        "example": "I feel stupid, therefore I am stupid.",
    },
    "personalization": {
        "description": "Assuming excessive personal responsibility for external events.",
        "example": "My team failed because of me.",
    },
}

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
_CRISIS_WORDS = frozenset(
    {
        "suicide",
        "kill myself",
        "end my life",
        "don't want to live",
        "self-harm",
        "hurt myself",
        "no point living",
    }
)


@dataclass
class TherapyMessage:
    id: str
    session_id: str
    role: str
    content: str
    timestamp: str
    emotional_tone: str = "neutral"
    detected_distortions: list[str] = field(default_factory=list)


@dataclass
class TherapySession:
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
    id: str
    name: str
    description: str
    framework: str
    category: str
    steps: list[str]
    duration_minutes: int
    evidence_level: str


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
        "strong",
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
        "strong",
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
        "strong",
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
        "strong",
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
        "strong",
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
        "strong",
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
        "moderate",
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
        "moderate",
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
        "strong",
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
        "moderate",
    ),
]


class EmotionalAnalyzer:
    def analyze_text(self, text: str) -> dict[str, Any]:
        lower = text.lower()
        words = set(lower.split())

        pos = len(words & _POSITIVE_WORDS)
        neg = len(words & _NEGATIVE_WORDS)
        stress = len(words & _STRESS_WORDS)
        crisis = any(phrase in lower for phrase in _CRISIS_WORDS)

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

        distortions = [
            k for k, v in COGNITIVE_DISTORTIONS.items() if any(w in lower for w in k.split("_"))
        ]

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
        matches = [e for e in _EXERCISES if e.framework == framework]
        if emotional_state in (EmotionalState.VERY_LOW, EmotionalState.LOW):
            matches = [
                e
                for e in matches
                if e.category in ("distress_tolerance", "mindfulness", "behavioral")
            ]
        return [asdict(e) for e in matches[:4]]


class ContentGenerator:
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
        pool = self._AFFIRMATIONS.get(category, self._AFFIRMATIONS["self_worth"])
        import random

        return {"category": category, "affirmation": random.choice(pool)}

    def generate_journaling_prompt(self, category: str) -> dict[str, str]:
        pool = self._JOURNAL_PROMPTS.get(category, self._JOURNAL_PROMPTS["gratitude"])
        import random

        return {"category": category, "prompt": random.choice(pool)}

    def generate_meditation_script(self, theme: str, duration: int) -> dict[str, Any]:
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


_MEASURES: dict[str, dict[str, Any]] = {
    "phq9": {
        "name": "PHQ-9",
        "full_name": "Patient Health Questionnaire-9",
        "min": 0,
        "max": 27,
        "higher_is_better": False,
        "cutoffs": [
            {"score": 5, "label": "Mild"},
            {"score": 10, "label": "Moderate"},
            {"score": 15, "label": "Moderately Severe"},
            {"score": 20, "label": "Severe"},
        ],
        "questions": [
            "Little interest or pleasure in doing things",
            "Feeling down, depressed, or hopeless",
            "Trouble falling or staying asleep, or sleeping too much",
            "Feeling tired or having little energy",
            "Poor appetite or overeating",
            "Feeling bad about yourself",
            "Trouble concentrating on things",
            "Moving or speaking slowly/being restless",
            "Thoughts of being better off dead or hurting yourself",
        ],
    },
    "gad7": {
        "name": "GAD-7",
        "full_name": "Generalized Anxiety Disorder-7",
        "min": 0,
        "max": 21,
        "higher_is_better": False,
        "cutoffs": [
            {"score": 5, "label": "Mild"},
            {"score": 10, "label": "Moderate"},
            {"score": 15, "label": "Severe"},
        ],
        "questions": [
            "Feeling nervous, anxious, or on edge",
            "Not being able to stop or control worrying",
            "Worrying too much about different things",
            "Trouble relaxing",
            "Being so restless it's hard to sit still",
            "Becoming easily annoyed or irritable",
            "Feeling afraid as if something awful might happen",
        ],
    },
    "pss10": {
        "name": "PSS-10",
        "full_name": "Perceived Stress Scale-10",
        "min": 0,
        "max": 40,
        "higher_is_better": False,
        "cutoffs": [{"score": 14, "label": "Moderate"}, {"score": 27, "label": "High"}],
        "questions": [
            "Upset because of something unexpected",
            "Unable to control important things",
            "Felt nervous and stressed",
            "Confident about handling personal problems",
            "Things going your way",
            "Could not cope with all the things you had to do",
            "Able to control irritations",
            "Felt on top of things",
            "Angry because of things outside your control",
            "Difficulties piling up so high you could not overcome them",
        ],
    },
    "isi": {
        "name": "ISI",
        "full_name": "Insomnia Severity Index",
        "min": 0,
        "max": 28,
        "higher_is_better": False,
        "cutoffs": [
            {"score": 8, "label": "Sub-threshold"},
            {"score": 15, "label": "Moderate"},
            {"score": 22, "label": "Severe"},
        ],
        "questions": [
            "Difficulty falling asleep",
            "Difficulty staying asleep",
            "Early morning awakenings",
            "Satisfied with current sleep pattern",
            "Noticeable impairment of daytime functioning",
            "Concerned/distressed about sleep problem",
            "Extent sleep problem interferes with daily functioning",
        ],
    },
    "wemwbs": {
        "name": "WEMWBS",
        "full_name": "Warwick-Edinburgh Mental Wellbeing Scale",
        "min": 14,
        "max": 70,
        "higher_is_better": True,
        "cutoffs": [
            {"score": 40, "label": "Low wellbeing"},
            {"score": 55, "label": "Moderate wellbeing"},
            {"score": 70, "label": "High wellbeing"},
        ],
        "questions": [
            "I've been feeling optimistic about the future",
            "I've been feeling useful",
            "I've been feeling relaxed",
            "I've been feeling interested in other people",
            "I've had energy to spare",
            "I've been dealing with problems well",
            "I've been thinking clearly",
            "I've been feeling good about myself",
            "I've been feeling close to other people",
            "I've been feeling confident",
            "I've been able to make up my own mind about things",
            "I've been feeling loved",
            "I've been interested in new things",
            "I've been feeling cheerful",
        ],
    },
}


class OutcomeScorer(PersistentEngineMixin):
    """Scores standardised outcome measures and reports progress trends.

    Scored assessments persist as one ``outcome`` row per user (engine
    ``"therapy"``); the measure catalogue itself is static.
    """

    _engine_name = "therapy"

    def __init__(self, db: Session | None = None) -> None:
        self._init_persistent(db)

    def get_assessment(self, measure_id: str) -> dict[str, Any]:
        m = _MEASURES.get(measure_id)
        if not m:
            raise KeyError(measure_id)
        return m

    def score_assessment(
        self, measure_id: str, responses: list[int], user_id: str
    ) -> dict[str, Any]:
        m = _MEASURES.get(measure_id)
        if not m:
            raise KeyError(measure_id)
        total = sum(responses)
        severity = "minimal"
        for cutoff in reversed(m["cutoffs"]):
            if total >= cutoff["score"]:
                severity = cutoff["label"]
                break
        record = {
            "measure_id": measure_id,
            "score": total,
            "severity": severity,
            "responses": responses,
            "date": datetime.now(UTC).isoformat(),
        }

        def _append(data: dict[str, Any]) -> dict[str, Any]:
            data["records"].append(record)
            return data

        self._mutate(
            "outcome",
            user_id,
            _append,
            user_id=user_id,
            create_default=lambda: {"records": []},
        )
        return record

    def get_progress(self, user_id: str, measure_id: str) -> dict[str, Any]:
        row = self._load("outcome", user_id)
        records = row["records"] if row is not None else []
        entries = [e for e in records if e["measure_id"] == measure_id]
        if len(entries) < 2:
            return {"entries": entries, "trend": "insufficient_data"}
        delta = entries[-1]["score"] - entries[0]["score"]
        m = _MEASURES[measure_id]
        if m["higher_is_better"]:
            trend = "improving" if delta > 0 else "declining" if delta < 0 else "stable"
        else:
            trend = "improving" if delta < 0 else "declining" if delta > 0 else "stable"
        return {"entries": entries, "trend": trend, "delta": delta}


class TherapySuite(PersistentEngineMixin):
    """Facade over therapy sessions, profiles, emotional analysis, interventions, outcomes.

    Sessions and profiles persist in the ORM ``GenericStore`` (engine
    ``"therapy"``) — see the module docstring for the entity model; without a
    database session the mixin's in-memory fallback keeps the same behaviour.
    """

    _engine_name = "therapy"

    def __init__(self, db: Session | None = None) -> None:
        self._init_persistent(db)
        self._analyzer = EmotionalAnalyzer()
        self._interventions = InterventionRecommender()
        self._content = ContentGenerator()
        self._outcomes = OutcomeScorer(db=db)

    def _default_profile(self, user_id: str) -> dict[str, Any]:
        return asdict(UserTherapyProfile(user_id=user_id))

    def start_session(self, user_id: str, framework: str) -> dict[str, Any]:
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

    def process_message(self, session_id: str, text: str, user_id: str) -> dict[str, Any]:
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
                response_text = (
                    "I hear that you're in significant pain."
                    " Your safety is the priority right now."
                    " Please contact a crisis line:"
                    " 988 (US) or text HOME to 741741."
                )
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
        return {
            "analysis": out["analysis"],
            "response": out["response"],
            "session_phase": updated["phase"],
            "crisis_level": updated["crisis_level"],
        }

    def end_session(self, session_id: str, user_id: str) -> dict[str, Any]:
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
        return self._owned_session(session_id, user_id)

    def get_profile(self, user_id: str) -> dict[str, Any]:
        return self._store_if_absent(
            "profile", user_id, self._default_profile(user_id), user_id=user_id
        )

    def update_profile(self, user_id: str, updates: dict[str, Any]) -> dict[str, Any]:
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
        self, user_id: str, score: int, energy: int, anxiety: int, sleep_hours: float
    ) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "id": uuid.uuid4().hex[:12],
            "score": max(1, min(10, score)),
            "energy": max(1, min(10, energy)),
            "anxiety": max(1, min(10, anxiety)),
            "sleep_hours": sleep_hours,
            "timestamp": datetime.now(UTC).isoformat(),
        }

        def _append(data: dict[str, Any]) -> dict[str, Any]:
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
        profile = self._load("profile", user_id)
        if profile is None:
            return []
        entries: list[dict[str, Any]] = profile["mood_entries"][-limit:]
        return entries

    def get_mood_summary(self, user_id: str, days: int = 7) -> dict[str, Any]:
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
        return self._analyzer

    @property
    def interventions(self) -> InterventionRecommender:
        return self._interventions

    @property
    def content(self) -> ContentGenerator:
        return self._content

    @property
    def outcomes(self) -> OutcomeScorer:
        return self._outcomes
