# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Therapy ORM
"""Tests for the persistence-backed therapy session store.

Covers session creation, lookup with the not-found return, completion with the
not-found return and per-user listing, and mood logging and listing. Uses the
in-memory backend (db=None); no Rust path.
"""

from __future__ import annotations

from fluctara.therapy.orm_sessions import ORMTherapySessionStore


def _eng() -> ORMTherapySessionStore:
    return ORMTherapySessionStore(db=None)


class TestSessions:
    def test_create_get_complete_list(self):
        eng = _eng()
        session = eng.create_session("u1", "calm", duration_min=45.0)
        assert eng.get_session(session["session_id"])["status"] == "scheduled"
        completed = eng.complete_session(session["session_id"])
        assert completed["status"] == "completed"
        assert "completed_at" in completed
        assert len(eng.list_sessions("u1")) == 1

    def test_get_missing(self):
        assert _eng().get_session("nope") is None

    def test_complete_missing(self):
        assert _eng().complete_session("nope") is None


class TestMood:
    def test_log_and_list(self):
        eng = _eng()
        mood = eng.log_mood("u1", 7.5, "feeling calm")
        assert mood["score"] == 7.5
        assert len(eng.list_mood_logs("u1")) == 1
