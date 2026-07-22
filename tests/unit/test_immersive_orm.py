# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Immersive ORM
"""Tests for the persistence-backed immersive scene store.

Covers scene creation, lookup with the not-found return and listing, and
session start, end with the not-found return and per-user listing. Uses the
in-memory backend (db=None); no Rust path.
"""

from __future__ import annotations

from fluctara.immersive.orm_scenes import ORMImmersiveSceneStore
from tests.unit._optional import must


def _eng() -> ORMImmersiveSceneStore:
    return ORMImmersiveSceneStore(db=None)


class TestScenes:
    def test_create_get_list(self) -> None:
        eng = _eng()
        scene = eng.create_scene("Forest", "visual", {"fog": True})
        assert must(eng.get_scene(scene["scene_id"]))["name"] == "Forest"
        assert len(eng.list_scenes()) == 1

    def test_get_missing(self) -> None:
        assert _eng().get_scene("nope") is None


class TestSessions:
    def test_start_end_list(self) -> None:
        eng = _eng()
        scene = eng.create_scene("Forest")
        session = eng.start_session("u1", scene["scene_id"])
        ended = eng.end_session(session["session_id"])
        assert must(ended)["status"] == "completed"
        assert "ended_at" in must(ended)
        assert len(eng.list_sessions("u1")) == 1

    def test_end_missing(self) -> None:
        assert _eng().end_session("nope") is None
