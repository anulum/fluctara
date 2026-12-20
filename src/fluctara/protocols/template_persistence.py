# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol-template session persistence
"""Durable per-user persistence for guided protocol-template sessions.

The template session lifecycle in :mod:`fluctara.protocols.templates`
(``start`` / ``advance`` / ``stop``) drives a process-global
``_ACTIVE_TEMPLATE_SESSIONS`` dict keyed by session id: a guided session — its
current phase index, phase clock and status — is lost on every restart, so a
user mid-protocol after a redeploy gets a 404 on their own running session.

This module records each session (a fully JSON-serialisable dict) to the shared
``GenericStore`` under engine ``"protocol_templates"``, keyed by session id with
the owner on the ``user_id`` column, and replays it into the in-memory working
set on first access after a restart. :class:`PersistedTemplateSessions` composes
the pure template functions (which keep the phase-scheduling logic and the
in-memory cache) with the store: hydrate-if-absent, write-back after every
mutation. Stopped and completed sessions stay as rows — the in-memory contract
never evicts them either, and a user may re-read a finished session's summary.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.protocols import templates

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


class TemplateSessionStore(PersistentEngineMixin):
    """ORM persistence of guided template sessions (engine ``"protocol_templates"``).

    One ``session`` entity per session id holds the serialised session dict; the
    owner is the authenticated ``user_id`` on the store's ``user_id`` column, so a
    load scoped to a foreign owner returns nothing and cannot be driven or probed.
    """

    _engine_name = "protocol_templates"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Bind the store to ``db``, or keep sessions in memory without one."""
        self._init_persistent(db)

    def save(self, session: dict[str, Any]) -> None:
        """Upsert one session under its id, owned by its ``user_id``."""
        self._store("session", session["session_id"], session, user_id=session["user_id"])

    def load(self, session_id: str, owner: str) -> dict[str, Any] | None:
        """Return the owner's persisted session, or ``None`` if absent or foreign-owned."""
        return self._load_owned("session", session_id, owner)


class PersistedTemplateSessions:
    """Template session lifecycle backed by :class:`TemplateSessionStore`.

    Wraps the pure :mod:`fluctara.protocols.templates` functions (which own the
    phase-scheduling logic and the process-global cache) with a per-request store,
    so a session hydrates from the database on first touch after a restart and is
    written back after every mutation. Not-found / foreign-owner cases still raise
    ``KeyError`` from the underlying functions, which the route maps to 404.
    """

    def __init__(self, db: Session | None) -> None:
        """Use a session store bound to this request's ``db``."""
        self._store = TemplateSessionStore(db)

    def _hydrate(self, session_id: str, owner: str) -> None:
        """Re-seat the owner's stored session into the cache if not already live."""
        if templates.has_template_session(session_id):
            return
        stored = self._store.load(session_id, owner)
        if stored is not None:
            templates.restore_template_session(stored)

    def start(self, protocol_id: str, user_id: str) -> dict[str, Any]:
        """Start a template session for ``user_id`` and persist it."""
        session = templates.start_protocol_template_session(protocol_id, user_id)
        self._store.save(session)
        return session

    def get(self, session_id: str, owner: str) -> dict[str, Any]:
        """Return the owner's session, reloading it from the store after a restart."""
        self._hydrate(session_id, owner)
        return templates.get_protocol_template_session(session_id, owner=owner)

    def advance(self, session_id: str, owner: str) -> dict[str, Any]:
        """Advance the owner's session to its next phase and persist it."""
        self._hydrate(session_id, owner)
        session = templates.advance_protocol_template_session(session_id, owner=owner)
        self._store.save(session)
        return session

    def stop(self, session_id: str, owner: str) -> dict[str, Any]:
        """Stop the owner's session and persist it."""
        self._hydrate(session_id, owner)
        session = templates.stop_protocol_template_session(session_id, owner=owner)
        self._store.save(session)
        return session
