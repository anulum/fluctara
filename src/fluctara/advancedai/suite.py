# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Advanced AI Suite
"""Advanced AI & personalisation suite.

Biorhythm, predictive recommendations, adaptive protocols, AI coaching.

Nothing here is an efficacy model. A recommendation is ranked by a time-of-day and
biorhythm heuristic (``heuristic_score``); ``predicted_effectiveness`` is only the
mean of the user's own recorded ratings for the recommended goal, or ``None`` when
there are none, and ``confidence`` is ``None`` because no calibrated estimate
exists. Coaching lines are supportive wording and make no physiological or outcome
claims (see ``fluctara.claims.policy``).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Any

from fluctara.first_use import made_once
from fluctara.platform.account_time import account_local_time


class CoachingStyle(StrEnum):
    """Supported conversational tones for the AI coaching engine."""

    ENCOURAGING = "encouraging"
    ANALYTICAL = "analytical"
    MEDITATIVE = "meditative"
    SCIENTIFIC = "scientific"
    HOLISTIC = "holistic"


@dataclass
class BiorhythmState:
    """Computed Fliess biorhythm values, critical days, and suggested activities."""

    physical: float
    emotional: float
    intellectual: float
    intuitive: float
    composite: float
    critical_days: list[str] = field(default_factory=list)
    optimal_activities: list[str] = field(default_factory=list)


#: Recorded ratings averaged for ``predicted_effectiveness`` (the most recent ones).
_RATINGS_PER_GOAL = 5
#: Inclusive upper bound on forecast horizon in days to prevent unbounded computation.
MAX_FORECAST_DAYS = 365


@dataclass
class PredictiveRecommendation:
    """A heuristic goal ranking with the user's own recorded ratings, never a prediction model.

    ``predicted_effectiveness`` is the mean of the user's last recorded ratings (0–1)
    for the recommended goal, or ``None`` without any; ``confidence`` stays ``None``
    because nothing is calibrated; ``heuristic_score`` is the ranking value that
    chose the goal and is not an effect size.
    """

    recommended_goal: str
    recommended_protocol: str
    optimal_time: str
    predicted_effectiveness: float | None
    confidence: float | None
    reasoning: str
    alternatives: list[str] = field(default_factory=list)
    personalization_factors: list[str] = field(default_factory=list)
    heuristic_score: float = 0.0
    effectiveness_basis: str = "none"
    recorded_ratings: int = 0


@dataclass
class AdaptiveProtocol:
    """Generated entrainment protocol parameters with applied adaptation notes."""

    base_frequency: float
    carrier_frequency: float
    beat_frequency: float
    modulation_depth: float
    visual_intensity: float
    session_duration: int
    ramp_duration: int
    adaptations: list[str] = field(default_factory=list)
    generation_reasoning: str = ""


@dataclass
class CoachingResponse:
    """Structured coaching reply with detected mood and suggested protocols."""

    message: str
    suggestions: list[str] = field(default_factory=list)
    encouragement: str = ""
    next_steps: list[str] = field(default_factory=list)
    relevant_protocols: list[str] = field(default_factory=list)
    mood_detected: str = "neutral"
    style_used: str = ""


_CYCLE_DAYS = {"physical": 23, "emotional": 28, "intellectual": 33, "intuitive": 38}
_COMPOSITE_WEIGHTS = {"physical": 0.30, "emotional": 0.30, "intellectual": 0.25, "intuitive": 0.15}

_CIRCADIAN = {
    "focus": {"06-10": 0.9, "10-14": 1.0, "14-16": 0.6, "16-20": 0.8, "20-24": 0.5},
    "relaxation": {"06-10": 0.6, "10-14": 0.5, "14-16": 0.8, "16-20": 0.9, "20-24": 1.0},
    "meditation": {"06-10": 1.0, "10-14": 0.7, "14-16": 0.6, "16-20": 0.7, "20-24": 0.9},
    "sleep": {"06-10": 0.2, "10-14": 0.1, "14-16": 0.3, "16-20": 0.5, "20-24": 1.0},
    "energy": {"06-10": 0.8, "10-14": 1.0, "14-16": 0.7, "16-20": 0.9, "20-24": 0.4},
    "creativity": {"06-10": 0.7, "10-14": 0.8, "14-16": 0.6, "16-20": 0.9, "20-24": 0.8},
}

_GOAL_TEMPLATES: dict[str, dict[str, float]] = {
    "focus": {"carrier": 200.0, "beat": 14.0, "mod": 0.7, "visual": 0.6, "duration": 25},
    "relaxation": {"carrier": 180.0, "beat": 10.0, "mod": 0.5, "visual": 0.4, "duration": 30},
    "meditation": {"carrier": 150.0, "beat": 6.0, "mod": 0.4, "visual": 0.3, "duration": 30},
    "sleep": {"carrier": 120.0, "beat": 2.0, "mod": 0.3, "visual": 0.2, "duration": 45},
    "energy": {"carrier": 220.0, "beat": 18.0, "mod": 0.8, "visual": 0.8, "duration": 20},
    "creativity": {"carrier": 190.0, "beat": 7.5, "mod": 0.6, "visual": 0.5, "duration": 25},
    "coherence": {"carrier": 170.0, "beat": 10.0, "mod": 0.5, "visual": 0.5, "duration": 30},
}

_MOOD_KEYWORDS: dict[str, list[str]] = {
    "stressed": ["stress", "anxious", "overwhelm", "panic", "worry", "tense"],
    "tired": ["tired", "exhausted", "fatigue", "sleepy", "drained", "worn"],
    "positive": ["great", "amazing", "happy", "energized", "excited", "good"],
    "low": ["sad", "depress", "down", "hopeless", "unmotivated", "empty"],
    "unfocused": ["distract", "focus", "concentrate", "scatter", "drift", "wander"],
}

_COACH_RESPONSES: dict[CoachingStyle, dict[str, dict[str, Any]]] = {
    CoachingStyle.ENCOURAGING: {
        "stressed": {
            "message": "You're doing great by reaching out. Let's ease that tension together.",
            "encouragement": "Every breath is a step forward.",
            "protocols": ["relaxation", "coherence"],
        },
        "tired": {
            "message": "Rest is productive. A short recovery session can restore your baseline.",
            "encouragement": "Your body knows what it needs.",
            "protocols": ["sleep", "relaxation"],
        },
        "default": {
            "message": "You're showing up — that's the first step.",
            "encouragement": "Small consistent sessions build lasting change.",
            "protocols": ["meditation"],
        },
    },
    CoachingStyle.ANALYTICAL: {
        "stressed": {
            "message": (
                "Your message reads as stressed. The coherence protocol is the closest"
                " match in the library for a calming session."
            ),
            "encouragement": (
                "Rate the session afterwards; your own ratings are the only effect data used here."
            ),
            "protocols": ["coherence", "relaxation"],
        },
        "tired": {
            "message": (
                "Your message reads as tired. The energy and focus protocols are the"
                " library's activating sessions; rest may serve you better."
            ),
            "encouragement": "Compare how you feel before and after; that record is yours.",
            "protocols": ["energy", "focus"],
        },
        "default": {
            "message": (
                "No clear mood in your message. Select a target goal to get that"
                " goal's session parameters."
            ),
            "encouragement": "Your recorded ratings show what works for you.",
            "protocols": ["focus"],
        },
    },
    CoachingStyle.MEDITATIVE: {
        "stressed": {
            "message": "Breathe into the tension. Let the sound carry you beneath the noise.",
            "encouragement": "Stillness is always available.",
            "protocols": ["meditation", "coherence"],
        },
        "tired": {
            "message": "Honour your fatigue. Deep rest is a sacred act.",
            "encouragement": "Let go of the doing.",
            "protocols": ["sleep", "meditation"],
        },
        "default": {
            "message": "Meet yourself where you are. The present moment is the only session.",
            "encouragement": "Presence is practice.",
            "protocols": ["meditation"],
        },
    },
    CoachingStyle.SCIENTIFIC: {
        "stressed": {
            "message": (
                "Stress keywords detected. Slow paced breathing is a studied relaxation"
                " technique; the coherence protocol paces it. Effects differ between people."
            ),
            "encouragement": "Measure your own response rather than relying on averages.",
            "protocols": ["coherence", "relaxation"],
        },
        "tired": {
            "message": (
                "Fatigue keywords detected. The sleep protocol plays slow, low-intensity"
                " sound; it does not replace sleep."
            ),
            "encouragement": "Track sleep and how rested you feel alongside sessions.",
            "protocols": ["sleep"],
        },
        "default": {
            "message": (
                "No specific state detected. Session parameters are set per goal; this"
                " app does not measure brain entrainment from them."
            ),
            "encouragement": "Your own ratings over time are the evidence that counts here.",
            "protocols": ["focus", "meditation"],
        },
    },
    CoachingStyle.HOLISTIC: {
        "stressed": {
            "message": (
                "Stress lives in the body as well as the mind."
                " Sound, breath, and intention work together."
            ),
            "encouragement": "Sound, breath and rest can work together for you.",
            "protocols": ["coherence", "relaxation"],
        },
        "tired": {
            "message": (
                "Depletion is often a signal to rebalance, not just rest. Nourish all dimensions."
            ),
            "encouragement": "Restoration is whole-system work.",
            "protocols": ["sleep", "meditation"],
        },
        "default": {
            "message": "Every session connects mind, body, and field. Trust the process.",
            "encouragement": "Coherence is your natural state.",
            "protocols": ["meditation", "coherence"],
        },
    },
}


def _biorhythm_value(birth_date: date, target: date, cycle_days: int) -> float:
    """Legacy Fliess biorhythm — kept for backwards compatibility."""
    elapsed = (target - birth_date).days
    return math.sin(2 * math.pi * elapsed / cycle_days)


def _ultradian_score(wake_hour: int, current_hour: int) -> float:
    """Ultradian Basic Rest-Activity Cycle (BRAC, Kleitman 1982).

    90-120 min attention cycles from wake time. Returns 0-1 where
    1 = peak alertness, 0 = trough (rest phase).
    """
    hours_awake = (current_hour - wake_hour) % 24
    if hours_awake > 16:
        return 0.1  # should be sleeping
    # 100-min cycle (Kleitman's median BRAC period)
    cycle_min = hours_awake * 60
    phase = math.cos(2 * math.pi * cycle_min / 100)
    # Circadian envelope: alertness peaks at wake+2h and wake+10h (post-lunch)
    circadian = 0.5 + 0.5 * math.cos(2 * math.pi * (hours_awake - 6) / 16)
    return max(0.0, min(1.0, 0.5 + 0.3 * phase + 0.2 * circadian))


def _optimal_activities(state: dict[str, float]) -> list[str]:
    acts: list[str] = []
    if state["physical"] > 0.5:
        acts.append("exercise")
    if state["intellectual"] > 0.5:
        acts.append("complex problem-solving")
    if state["emotional"] > 0.5:
        acts.append("social connection")
    if state["intuitive"] > 0.5:
        acts.append("creative work")
    if not acts:
        acts.append("rest and recovery")
    return acts


def _critical_dates(birth_date: date, days_ahead: int, start_date: date) -> list[str]:
    """Return ISO dates within ``days_ahead`` of ``start_date`` where any cycle crosses zero."""
    critical: list[str] = []
    start_ord = start_date.toordinal()
    max_ord = date.max.toordinal()
    for d in range(days_ahead):
        if start_ord + d > max_ord:
            break
        target = date.fromordinal(start_ord + d)
        for cycle in _CYCLE_DAYS.values():
            val = _biorhythm_value(birth_date, target, cycle)
            if abs(val) < 0.1:
                critical.append(target.isoformat())
                break
    return sorted(set(critical))


def _detect_mood(message: str) -> str:
    lower = message.lower()
    for mood, keywords in _MOOD_KEYWORDS.items():
        if any(k in lower for k in keywords):
            return mood
    return "neutral"


def _circadian_score(goal: str, hour: int) -> float:
    slots = _CIRCADIAN.get(goal, {})
    for slot, score in slots.items():
        lo, hi = map(int, slot.split("-"))
        if lo <= hour < hi:
            return score
    return 0.6


class NumericHintRefusal(ValueError):
    """A deliberately authored refusal of a caller's numeric adaptation hint."""


def _numeric_hint(value: Any, field_name: str) -> float:
    """Convert one supplied adaptation hint without retaining interpreter error text.

    Parameters
    ----------
    value : Any
        Caller-supplied JSON scalar or malformed container. Numeric strings
        and booleans retain their existing float conversion semantics.
    field_name : str
        Authored field name, never a supplied value or caught exception.

    Returns
    -------
    float
        Finite value in the caller's existing units; no range or unit conversion.

    Raises
    ------
    NumericHintRefusal
        If conversion is invalid, overflows, or produces a nonfinite value.
    """
    try:
        numeric = float(value)
    except OverflowError as exc:
        raise NumericHintRefusal(f"'{field_name}' must be finite") from exc
    except (TypeError, ValueError) as exc:
        raise NumericHintRefusal(f"'{field_name}' must be numeric") from exc
    if not math.isfinite(numeric):
        raise NumericHintRefusal(f"'{field_name}' must be finite")
    return numeric


class BiorhythmCalculator:
    """Stateless calculator for legacy Fliess biorhythm cycles and forecasts."""

    @classmethod
    def calculate(cls, birth_date: date, target_date: date | None = None) -> BiorhythmState:
        """Compute cycle values and 7-day critical dates from ``target_date``, or the UTC day."""
        target = target_date or _utc_now().date()
        vals = {k: _biorhythm_value(birth_date, target, v) for k, v in _CYCLE_DAYS.items()}
        composite = sum(_COMPOSITE_WEIGHTS[k] * vals[k] for k in vals)
        return BiorhythmState(
            physical=round(vals["physical"], 4),
            emotional=round(vals["emotional"], 4),
            intellectual=round(vals["intellectual"], 4),
            intuitive=round(vals["intuitive"], 4),
            composite=round(composite, 4),
            critical_days=_critical_dates(birth_date, 7, target),
            optimal_activities=_optimal_activities(vals),
        )

    @classmethod
    def forecast(
        cls, birth_date: date, days_ahead: int = 7, start: date | None = None
    ) -> list[dict[str, Any]]:
        """Generate a bounded biorhythm forecast for ``1..365`` days.

        Parameters
        ----------
        birth_date : date
            Date of birth from which cycle phases are calculated.
        days_ahead : int
            Number of daily values to generate, including the first day.
        start : date | None
            First day of the forecast; the current UTC day when omitted.

        Returns
        -------
        list[dict[str, Any]]
            Daily cycle values and dates from the first day on.

        Raises
        ------
        ValueError
            If ``days_ahead`` is outside ``1..365``.
        """
        if days_ahead < 1 or days_ahead > MAX_FORECAST_DAYS:
            raise ValueError(f"days_ahead must be between 1 and {MAX_FORECAST_DAYS}")
        first = (start or _utc_now().date()).toordinal()
        return [
            {
                "date": date.fromordinal(day).isoformat(),
                **asdict(cls.calculate(birth_date, date.fromordinal(day))),
            }
            for day in range(first, first + days_ahead)
        ]


def _utc_now() -> datetime:
    """Return the current time in UTC."""
    return datetime.now(UTC)


def _account_today(user_id: str) -> date:
    """Return the current day on the account's clock."""
    return account_local_time(user_id, _utc_now()).date()


class SessionRecommender:
    """Records session history and predicts the optimal next session/goal."""

    def __init__(self, clock: Callable[[], datetime] = _utc_now) -> None:
        """Initialise an empty per-user session history.

        Parameters
        ----------
        clock : Callable[[], datetime]
            Current time. It stamps the recorded sessions, and its account-local hour selects the
            part of the day by which the goals are ranked.
        """
        self._clock = clock
        self._history: dict[str, list[dict[str, Any]]] = {}

    def erase_user(self, user_id: str) -> int:
        """Remove the account's recorded outcomes and return the number removed."""
        return len(self._history.pop(user_id, ()))

    def record_session(self, user_id: str, session_data: dict[str, Any]) -> None:
        """Append one timestamped session outcome for ``user_id``."""
        self._history.setdefault(user_id, []).append(
            {"timestamp": self._clock().isoformat(), **session_data}
        )

    def predict_optimal_session(
        self,
        user_id: str,
        biorhythm: BiorhythmState | None = None,
        biometrics: dict[str, Any] | None = None,
        goals: list[str] | None = None,
    ) -> PredictiveRecommendation:
        """Rank goals and report the suggested hour in the account's time zone."""
        history = self._history.get(user_id, [])
        hour = account_local_time(user_id, self._clock()).hour
        candidate_goals = goals or list(_GOAL_TEMPLATES.keys())

        # Coerce the one biometric reading we branch on once, up front, so a
        # non-numeric client value rejects cleanly before any scoring work.
        hrv = _numeric_hint(biometrics.get("hrv", 50), "hrv") if biometrics else None

        scores: dict[str, float] = {}
        for g in candidate_goals:
            base = _circadian_score(g, hour)
            if biorhythm:
                if g in ("focus", "creativity") and biorhythm.intellectual > 0.3:
                    base += 0.1
                if g in ("relaxation", "sleep") and biorhythm.composite < -0.2:
                    base += 0.15
            if hrv is not None and hrv < 30 and g in ("relaxation", "coherence"):
                base += 0.2
            scores[g] = base

        best_goal = max(scores, key=lambda g: scores[g])
        ratings = [
            float(session["effectiveness"])
            for session in history
            if session.get("goal") == best_goal
            and isinstance(session.get("effectiveness"), int | float)
            and math.isfinite(session["effectiveness"])
        ][-_RATINGS_PER_GOAL:]
        factors = ["circadian rhythm", "time of day"]
        if biorhythm:
            factors.append("biorhythm state")
        if biometrics:
            factors.append("current biometrics")

        hour_str = f"{hour:02d}:00"
        alternatives = [g for g in sorted(scores, key=lambda g: scores[g], reverse=True)[1:4]]

        return PredictiveRecommendation(
            recommended_goal=best_goal,
            recommended_protocol=best_goal,
            optimal_time=hour_str,
            predicted_effectiveness=round(sum(ratings) / len(ratings), 2) if ratings else None,
            confidence=None,
            reasoning=(
                f"Heuristic score {scores[best_goal]:.2f} at {hour_str} favours {best_goal};"
                " it ranks goals and is not an effect estimate."
            ),
            alternatives=alternatives,
            personalization_factors=factors,
            heuristic_score=round(scores[best_goal], 2),
            effectiveness_basis="own_recorded_ratings" if ratings else "none",
            recorded_ratings=len(ratings),
        )


class AdaptiveProtocolGenerator:
    """Builds goal-template entrainment protocols adjusted for state and experience."""

    def generate(
        self,
        goal: str,
        user_profile: dict[str, Any] | None = None,
        current_state: dict[str, Any] | None = None,
        biorhythm: BiorhythmState | None = None,
    ) -> AdaptiveProtocol:
        """Generate an adapted protocol for ``goal`` using optional state and profile hints."""
        tmpl = _GOAL_TEMPLATES.get(goal, _GOAL_TEMPLATES["meditation"])
        duration = int(tmpl["duration"])
        adaptations: list[str] = []

        mod = tmpl["mod"]
        visual = tmpl["visual"]
        beat = tmpl["beat"]

        if biorhythm and biorhythm.composite < -0.3:
            mod = max(0.2, mod - 0.1)
            adaptations.append("reduced modulation depth for low biorhythm day")

        if current_state:
            stress = _numeric_hint(current_state.get("stress_level", 5), "stress_level")
            if stress > 7:
                beat = max(1.0, beat - 2.0)
                adaptations.append("beat frequency lowered for high-stress state")
            fatigue = _numeric_hint(current_state.get("fatigue_level", 5), "fatigue_level")
            if fatigue > 7:
                duration = min(duration + 10, 60)
                adaptations.append("session duration extended for recovery")

        if user_profile:
            exp = user_profile.get("experience_level", "beginner")
            if exp == "beginner":
                mod = max(0.2, mod - 0.05)
                adaptations.append("modulation reduced for beginner profile")

        ramp = max(1, int(duration * 0.12))
        return AdaptiveProtocol(
            base_frequency=tmpl["carrier"],
            carrier_frequency=tmpl["carrier"],
            beat_frequency=round(beat, 2),
            modulation_depth=round(mod, 2),
            visual_intensity=round(visual, 2),
            session_duration=duration,
            ramp_duration=ramp,
            adaptations=adaptations,
            generation_reasoning=(
                f"Template '{goal}' with {len(adaptations)} adaptive adjustment(s)."
            ),
        )


class AICoach:
    """Style- and mood-aware coaching responses."""

    def get_coaching_response(
        self,
        user_id: str,
        message: str,
        style: CoachingStyle,
        context: dict[str, Any] | None = None,
    ) -> CoachingResponse:
        """Return a supportive coaching response matching detected mood and ``style``."""
        mood = _detect_mood(message)
        style_map = _COACH_RESPONSES.get(style, _COACH_RESPONSES[CoachingStyle.ENCOURAGING])
        entry = style_map.get(mood, style_map.get("default", {}))

        suggestions = [
            f"Try a {p} protocol session" for p in entry.get("protocols", ["meditation"])
        ]
        next_steps = [
            "Open the protocol panel",
            "Start a 5-minute session",
            "Log how you feel after",
        ]

        return CoachingResponse(
            message=entry.get("message", "I'm here to support your journey."),
            suggestions=suggestions,
            encouragement=entry.get("encouragement", "You're doing well."),
            next_steps=next_steps,
            relevant_protocols=entry.get("protocols", ["meditation"]),
            mood_detected=mood,
            style_used=style.value,
        )


class AdvancedAISuite:
    """Facade composing biorhythm, session recommendation, adaptive protocols and coaching."""

    def __init__(self) -> None:
        """Initialise in-memory birth dates, recommender, protocol generator, and coach."""
        self._birth_dates: dict[str, date] = {}
        self._biorhythm = BiorhythmCalculator()
        self._predictive = SessionRecommender()
        self._protocol_gen = AdaptiveProtocolGenerator()
        self._coach = AICoach()

    def erase_user(self, user_id: str) -> int:
        """Remove the account's birth date and local learning history."""
        birth_date = self._birth_dates.pop(user_id, None)
        return int(birth_date is not None) + self._predictive.erase_user(user_id)

    def set_user_birth_date(self, user_id: str, birth_date: date) -> None:
        """Store ``birth_date`` for ``user_id``."""
        self._birth_dates[user_id] = birth_date

    def get_biorhythm(self, user_id: str, target_date: date | None = None) -> BiorhythmState | None:
        """Return the state for ``target_date``, or ``None`` without a birth date.

        Without ``target_date`` it is the current day in the account's time zone.
        """
        bd = self._birth_dates.get(user_id)
        if not bd:
            return None
        return BiorhythmCalculator.calculate(bd, target_date or _account_today(user_id))

    def get_biorhythm_forecast(
        self, user_id: str, days_ahead: int = 7
    ) -> list[dict[str, Any]] | None:
        """Return a bounded forecast from the account's current day, or ``None`` if unset."""
        bd = self._birth_dates.get(user_id)
        if not bd:
            return None
        return BiorhythmCalculator.forecast(bd, days_ahead, _account_today(user_id))

    def get_recommendation(
        self,
        user_id: str,
        biometrics: dict[str, Any] | None = None,
        goals: list[str] | None = None,
    ) -> PredictiveRecommendation:
        """Recommend a goal and protocol for ``user_id``."""
        biorhythm = self.get_biorhythm(user_id)
        return self._predictive.predict_optimal_session(user_id, biorhythm, biometrics, goals)

    def generate_protocol(
        self,
        goal: str,
        user_id: str | None = None,
        user_profile: dict[str, Any] | None = None,
        current_state: dict[str, Any] | None = None,
    ) -> AdaptiveProtocol:
        """Generate an adapted protocol for ``goal`` and optional ``user_id``."""
        biorhythm = self.get_biorhythm(user_id) if user_id else None
        return self._protocol_gen.generate(goal, user_profile, current_state, biorhythm)

    def record_session_outcome(
        self, user_id: str, goal: str, protocol: str, effectiveness: float, duration: int
    ) -> None:
        """Record a completed session rating for ``user_id``."""
        self._predictive.record_session(
            user_id,
            {
                "goal": goal,
                "protocol": protocol,
                "effectiveness": effectiveness,
                "duration": duration,
            },
        )

    def get_user_patterns(self, user_id: str) -> dict[str, Any]:
        """Summarise ``user_id``'s top recorded goals and total session count."""
        history = self._predictive._history.get(user_id, [])
        if not history:
            return {"sessions": 0, "patterns": []}
        goals = [s.get("goal") for s in history if s.get("goal")]
        from collections import Counter

        top = Counter(goals).most_common(3)
        return {
            "sessions": len(history),
            "patterns": [{"goal": g, "count": c} for g, c in top],
        }

    def chat(
        self,
        user_id: str,
        message: str,
        style: CoachingStyle,
        context: dict[str, Any] | None = None,
    ) -> CoachingResponse:
        """Generate a coaching response for ``user_id`` in ``style``."""
        return self._coach.get_coaching_response(user_id, message, style, context)


_instance: AdvancedAISuite | None = None


def erase_user_data(user_id: str) -> int:
    """Erase the account's records from the process-wide suite if it exists."""
    suite = _instance
    return 0 if suite is None else suite.erase_user(user_id)


@made_once
def get_suite() -> AdvancedAISuite:
    """Return the process-wide :class:`AdvancedAISuite` singleton."""
    global _instance
    if _instance is None:
        _instance = AdvancedAISuite()
    return _instance
