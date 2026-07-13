# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test fNIRS ORM
"""Tests for the persistence-backed fNIRS session store.

Covers session start, ending with the not-found return and per-user listing,
and reading storage and listing. Uses the in-memory backend (db=None); no Rust
path.
"""

from __future__ import annotations

from fluctara.fnirs.orm_sessions import ORMFNIRSSessionStore


def _eng() -> ORMFNIRSSessionStore:
    return ORMFNIRSSessionStore(db=None)


class TestSessions:
    def test_start_end_list(self):
        eng = _eng()
        session = eng.start_session("u1", device_id="dev1", channels=16)
        assert session["channels"] == 16
        ended = eng.end_session(session["session_id"])
        assert ended["status"] == "completed"
        assert "ended_at" in ended
        assert len(eng.list_sessions("u1")) == 1

    def test_end_missing(self):
        assert _eng().end_session("nope") is None


class TestReadings:
    def test_store_and_list(self):
        eng = _eng()
        session = eng.start_session("u1")
        reading = eng.store_reading(session["session_id"], channel=3, hbo=0.5, hbr=-0.2)
        assert reading["channel"] == 3
        assert len(eng.list_readings()) == 1
