# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Brain-coach session persistence
"""Durable per-user persistence for brain-coach conversations.

The :class:`~fluctara.intelligence.coach.BrainCoach` kept each coaching
conversation — its style and the running transcript of coach/user turns — in a
process-global ``_sessions`` dict keyed by session id, so a user mid-conversation
got a 404 on their own session after a restart and the whole exchange was lost.

This module records each session (a JSON-serialisable transcript) to the shared
``GenericStore`` under engine ``"intelligence_coach"``, keyed by session id with
the owner on the ``user_id`` column, and replays it into the in-memory working
set on first access after a restart. :class:`PersistedCoach` composes the coach
(which owns the reply logic and the in-memory cache) with the store:
hydrate-if-absent, write-back after every turn.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.intelligence.coach import (
    BrainCoach,
    CoachingStyle,
    CoachMessage,
    CoachSession,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


class CoachSessionStore(PersistentEngineMixin):
    """ORM persistence of brain-coach conversations (engine ``"intelligence_coach"``).

    One ``session`` entity per session id holds the serialised conversation; the
    owner is the authenticated ``user_id`` on the store's ``user_id`` column, so a
    load scoped to a foreign owner returns nothing.
    """

    _engine_name = "intelligence_coach"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Bind the store to ``db``, or keep conversations in memory without one."""
        self._init_persistent(db)

    @staticmethod
    def _encode(session: CoachSession) -> dict[str, Any]:
        return {
            "session_id": session.session_id,
            "user_id": session.user_id,
            "style": session.style.value,
            "created_at": session.created_at,
            "messages": [[m.role, m.text, m.timestamp] for m in session.messages],
        }

    @staticmethod
    def _decode(data: dict[str, Any]) -> CoachSession:
        return CoachSession(
            session_id=str(data["session_id"]),
            user_id=str(data["user_id"]),
            style=CoachingStyle(data["style"]),
            created_at=str(data["created_at"]),
            messages=[
                CoachMessage(role=str(role), text=str(text), timestamp=str(ts))
                for role, text, ts in data["messages"]
            ],
        )

    def save(self, session: CoachSession) -> None:
        """Upsert one conversation under its id, owned by its ``user_id``."""
        self._store("session", session.session_id, self._encode(session), user_id=session.user_id)

    def load(self, session_id: str, owner: str) -> CoachSession | None:
        """Return the owner's persisted conversation, or ``None`` if absent/foreign-owned."""
        data = self._load_owned("session", session_id, owner)
        if data is None:
            return None
        return self._decode(data)


class PersistedCoach:
    """Brain-coach conversation lifecycle backed by :class:`CoachSessionStore`.

    Wraps a process-global :class:`BrainCoach` with a per-request store, so a
    conversation hydrates from the database on first touch after a restart and is
    written back after every turn. Not-found / foreign-owner cases return ``None``
    (mapped to 404 at the route), exactly as the underlying coach does.
    """

    def __init__(self, coach: BrainCoach, db: Session | None) -> None:
        """Wrap ``coach`` with a store bound to this request's ``db``."""
        self._coach = coach
        self._store = CoachSessionStore(db)

    def _hydrate(self, session_id: str, owner: str) -> None:
        if self._coach.has_session(session_id):
            return
        stored = self._store.load(session_id, owner)
        if stored is not None:
            self._coach.restore_session(stored)

    def start(self, user_id: str, style: CoachingStyle) -> CoachSession:
        """Start a conversation and persist it."""
        session = self._coach.start_session(user_id, style)
        self._store.save(session)
        return session

    def message(
        self, session_id: str, text: str, biometric_context: str, owner: str
    ) -> CoachMessage | None:
        """Answer a message in the owner's conversation and persist the transcript.

        ``None`` when the session is missing or belongs to someone else.
        """
        self._hydrate(session_id, owner)
        # Resolve (owner-scoped) first: a missing or foreign session is a no-op.
        # On success ``process_message`` mutates this same object in place, so the
        # post-turn transcript is what gets written back.
        session = self._coach.get_session(session_id, owner=owner)
        if session is None:
            return None
        msg = self._coach.process_message(session_id, text, biometric_context, owner=owner)
        self._store.save(session)
        return msg

    def get_session(self, session_id: str, owner: str) -> CoachSession | None:
        """Return the owner's conversation, loaded from the store if not live; else ``None``."""
        self._hydrate(session_id, owner)
        return self._coach.get_session(session_id, owner=owner)
