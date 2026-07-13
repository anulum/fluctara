# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Temporal ORM
"""Tests for the persistence-backed temporal engine.

Covers timeline creation, lookup with the not-found return and per-user
listing, and event creation with default and explicit timestamps, lookup with
the not-found return and deletion. Uses the in-memory backend (db=None); no
Rust path.
"""

from __future__ import annotations

from fluctara.temporal.orm_timelines import ORMTimelineStore


def _eng() -> ORMTimelineStore:
    return ORMTimelineStore(db=None)


class TestTimelines:
    def test_create_get_list(self):
        eng = _eng()
        timeline = eng.create_timeline("u1", "Recovery", "desc")
        assert eng.get_timeline(timeline["timeline_id"])["name"] == "Recovery"
        assert len(eng.list_timelines("u1")) == 1

    def test_get_missing(self):
        assert _eng().get_timeline("nope") is None


class TestEvents:
    def test_add_default_and_explicit_timestamp(self):
        eng = _eng()
        timeline = eng.create_timeline("u1", "Recovery")
        auto = eng.add_event(timeline["timeline_id"], "milestone")
        explicit = eng.add_event(
            timeline["timeline_id"], "session", timestamp="2026-01-01T00:00:00"
        )
        assert auto["timestamp"]  # default now
        assert explicit["timestamp"] == "2026-01-01T00:00:00"

    def test_get_and_delete(self):
        eng = _eng()
        timeline = eng.create_timeline("u1", "Recovery")
        event = eng.add_event(timeline["timeline_id"], "milestone", data={"score": 90})
        assert eng.get_event(event["event_id"])["data"]["score"] == 90
        assert eng.delete_event(event["event_id"]) is True

    def test_get_missing(self):
        assert _eng().get_event("nope") is None
