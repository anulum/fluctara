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

from sqlalchemy.orm import Session

from fluctara.therapy.content import ContentGenerator
from fluctara.therapy.interventions import _EXERCISES as _EXERCISES
from fluctara.therapy.interventions import InterventionRecommender
from fluctara.therapy.models import (
    ConversationPhase,
    CrisisLevel,
    EmotionalState,
    TherapeuticExercise,
    TherapyFramework,
    TherapyMessage,
    TherapySession,
    UserTherapyProfile,
)
from fluctara.therapy.outcomes import OutcomeScorer
from fluctara.therapy.sessions import TherapySessions
from fluctara.therapy.text_analysis import EmotionalAnalyzer

__all__ = [
    "TherapySuite",
    "ContentGenerator",
    "InterventionRecommender",
    "OutcomeScorer",
    "EmotionalAnalyzer",
    "ConversationPhase",
    "CrisisLevel",
    "EmotionalState",
    "TherapeuticExercise",
    "TherapyFramework",
    "TherapyMessage",
    "TherapySession",
    "UserTherapyProfile",
]


class TherapySuite(TherapySessions):
    """Facade over therapy sessions, profiles, emotional analysis, interventions, outcomes.

    Sessions and profiles persist in the ORM ``GenericStore`` (engine
    ``"therapy"``) — see the module docstring for the entity model; without a
    database session the mixin's in-memory fallback keeps the same behaviour.
    Since 2026-11-25 they are sealed at rest, like the ``OutcomeScorer`` rows of the
    same engine; rows stored earlier are sealed by ``fluctara ops phi-reseal``.
    """

    def __init__(self, db: Session | None = None) -> None:
        """Bind to ``db``, or keep state in memory when no session is given."""
        super().__init__(db)
        self._content = ContentGenerator()
        self._outcomes = OutcomeScorer(db=db)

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
