# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Immersive ORM
"""Tests for the persistence-backed immersive scene store.

Covers scene creation, lookup with the not-found return and listing, and
session start, end with the not-found return and per-user listing. Exercise both the
in-memory store and a SQLite file reopened across connections.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.immersive.orm_scenes import ORMImmersiveSceneStore
from tests.unit._optional import must


def _eng() -> ORMImmersiveSceneStore:
    """Create an isolated in-memory store for one test."""
    return ORMImmersiveSceneStore(db=None)


class TestScenes:
    """Check in-memory scene lookup and listing."""

    def test_create_get_list(self) -> None:
        """Find a newly created scene by its generated ID and in the catalogue."""
        eng = _eng()
        scene = eng.create_scene("Forest", "visual", {"fog": True})
        assert must(eng.get_scene(scene["scene_id"]))["name"] == "Forest"
        assert len(eng.list_scenes()) == 1

    def test_get_missing(self) -> None:
        """Return None when no scene has the requested ID."""
        assert _eng().get_scene("nope") is None


class TestSessions:
    """Exercise the in-memory session lifecycle."""

    def test_start_end_list(self) -> None:
        """Keep completed sessions visible to their owner."""
        eng = _eng()
        scene = eng.create_scene("Forest")
        session = eng.start_session("u1", scene["scene_id"])
        ended = eng.end_session(session["session_id"])
        assert must(ended)["status"] == "completed"
        assert "ended_at" in must(ended)
        assert len(eng.list_sessions("u1")) == 1

    def test_end_missing(self) -> None:
        """Leave the store unchanged when ending an unknown session."""
        assert _eng().end_session("nope") is None


def test_completed_session_retains_owner_after_reopen(tmp_path: Path) -> None:
    """Reopen the SQLite file and check ownership before applying the result limit."""
    engine = create_engine(sqlite_url_for_path(tmp_path / "scenes.db"))
    Base.metadata.tables[GenericStore.__tablename__].create(engine)
    with Session(engine) as db:
        store = ORMImmersiveSceneStore(db)
        scene = store.create_scene("Reef", config={"layers": ["shore", "water"]})
        first = store.start_session("listener", scene["scene_id"])
        other = store.start_session("guest", scene["scene_id"])
    engine.dispose()
    with Session(engine) as db:
        store = ORMImmersiveSceneStore(db)
        assert store.get_scene(scene["scene_id"]) == scene
        ended = must(store.end_session(first["session_id"]))
        assert ended["started_at"] == first["started_at"]
        assert ended["status"] == "completed"
    engine.dispose()
    with Session(engine) as db:
        store = ORMImmersiveSceneStore(db)
        assert store.list_sessions("listener", limit=1) == [ended]
        assert store.list_sessions("guest") == [other]
        assert {row["session_id"] for row in store.list_sessions()} == {
            first["session_id"],
            other["session_id"],
        }
    engine.dispose()
