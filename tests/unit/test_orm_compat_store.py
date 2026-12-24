# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Therapy Compat Store Unit Tests
"""Unit tests for :class:`ORMTherapyCompatStore`.

These exercise the ``db=None`` in-memory fallback (used by tests and CLI): the
owner-scoping, the active-session/profile gauges, and the audit write reduced to
a no-op when no database session is bound. The persisted (sealed) DB path is
covered end-to-end by the therapy compat integration suites.
"""

from __future__ import annotations

from typing import Any

from fluctara.therapy.orm_compat_store import ORMTherapyCompatStore


def _session(session_id: str, user_id: str, *, ended: bool) -> dict[str, Any]:
    return {
        "id": session_id,
        "user_id": user_id,
        "ended_at": "2026-01-01T00:00:00+00:00" if ended else None,
        "messages": [],
    }


def _profile(user_id: str) -> dict[str, Any]:
    return {"user_id": user_id, "session_history": [], "mood_entries": []}


class TestInMemoryFallback:
    def test_session_round_trip_is_owner_scoped(self) -> None:
        store = ORMTherapyCompatStore(db=None)
        store.save_session(_session("sess_a", "alice", ended=False))
        assert store.get_owned_session("sess_a", "alice") is not None
        # A foreign owner folds to the same None a missing id returns.
        assert store.get_owned_session("sess_a", "mallory") is None
        assert store.get_owned_session("sess_missing", "alice") is None

    def test_count_active_sessions_ignores_ended(self) -> None:
        store = ORMTherapyCompatStore(db=None)
        store.save_session(_session("sess_open", "alice", ended=False))
        store.save_session(_session("sess_done", "alice", ended=True))
        store.save_session(_session("sess_other", "bob", ended=False))
        assert store.count_active_sessions() == 0
        assert store.count_active_sessions("alice") == 1
        assert store.count_active_sessions("eve") == 0

    def test_profile_round_trip_and_count(self) -> None:
        store = ORMTherapyCompatStore(db=None)
        assert store.get_profile("alice") is None
        store.save_profile(_profile("alice"))
        store.save_profile(_profile("bob"))
        assert store.get_profile("alice") is not None
        assert store.count_profiles() == 0
        assert store.count_profiles("alice") == 1
        assert store.count_profiles("bob") == 1
        assert store.count_profiles("eve") == 0

    def test_record_audit_is_a_noop_without_a_db(self) -> None:
        store = ORMTherapyCompatStore(db=None)
        # No database session bound → the audit write is skipped, not attempted
        # (and the skipped write must not raise).
        store.record_audit("therapy.session.start", "alice", "therapy_session", "sess_a")
