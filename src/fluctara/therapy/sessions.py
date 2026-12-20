# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Scripted therapy conversations and session ownership
"""Scripted therapy conversations and session ownership."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.therapy.interventions import InterventionRecommender
from fluctara.therapy.models import (
    ConversationPhase,
    CrisisLevel,
    EmotionalState,
    TherapyMessage,
    TherapySession,
)
from fluctara.therapy.profiles import TherapyProfiles
from fluctara.therapy.text_analysis import EmotionalAnalyzer
from fluctara.wellness.crisis_support import crisis_reply, crisis_support


class TherapySessions(TherapyProfiles):
    """Advance conversations against the same store that counts sessions on profiles."""

    def __init__(self, db: Session | None = None) -> None:
        """Bind to ``db``, or keep state in memory when no session is given."""
        super().__init__(db)
        self._analyzer = EmotionalAnalyzer()
        self._interventions = InterventionRecommender()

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

        Parameters
        ----------
        session_id : str
            Session to which the operation belongs.
        text : str
            Input text to parse.
        user_id : str
            Account identifier used to scope the operation.
        region : str | None
            Jurisdiction for the compliance record.

        Returns
        -------
        dict[str, Any]
            Response to the submitted message.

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
