# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Brain-coach Conversation Persistence Tests
"""Restart-survival contract for brain-coach conversations.

Pins the Tier 4.2 conversion of ``BrainCoach._sessions`` onto the ORM store
(engine ``"intelligence_coach"``): a coaching conversation — its style and the
running transcript of coach/user turns — survives a process restart (simulated
by dropping the process-global coach over the same database); a hydrated
conversation continues, its transcript growing across the boundary; the row is
owner-scoped so one account cannot read or drive another's conversation; and the
stored row shape is pinned.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import fluctara.api.v1.braincoach as braincoach
from fluctara.db.deps import get_db
from fluctara.db.models import Base, GenericStore
from fluctara.intelligence.coach import BrainCoach, CoachingStyle, CoachMessage, CoachSession
from fluctara.intelligence.coach_persistence import CoachSessionStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/coach"

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _fresh() -> Iterator[None]:
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    braincoach._coach = None
    yield
    braincoach._coach = None


def _restart() -> None:
    """Drop the process-global coach; the database is the only surviving state."""
    braincoach._coach = None


def _as(uid: str) -> TestClient:
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return client


def _rows() -> dict[tuple[str, str], str | None]:
    with _TestSession() as db:
        q = db.query(GenericStore).filter(GenericStore.engine == "intelligence_coach")
        return {(r.entity_type, r.entity_id): r.user_id for r in q.all()}


def _start(client: TestClient, style: str = "supportive") -> str:
    r = client.post(f"{_BASE}/start", json={"style": style})
    assert r.status_code == 200, r.text
    return str(r.json()["session_id"])


class TestStoreRoundTrip:
    def test_save_and_load(self) -> None:
        session = CoachSession(
            session_id="s1",
            user_id="srt_a",
            style=CoachingStyle.ANALYTICAL,
            created_at="2026-07-17T00:00:00+00:00",
            messages=[CoachMessage("coach", "Hello", "2026-07-17T00:00:00+00:00")],
        )
        with _TestSession() as db:
            CoachSessionStore(db=db).save(session)
        with _TestSession() as db:
            loaded = CoachSessionStore(db=db).load("s1", "srt_a")
        assert loaded is not None
        assert loaded.user_id == "srt_a"
        assert loaded.style is CoachingStyle.ANALYTICAL
        assert [(m.role, m.text) for m in loaded.messages] == [("coach", "Hello")]

    def test_foreign_owner_loads_none(self) -> None:
        session = CoachSession(
            session_id="s2", user_id="owner_a", style=CoachingStyle.MINIMAL, created_at="t"
        )
        with _TestSession() as db:
            CoachSessionStore(db=db).save(session)
        with _TestSession() as db:
            assert CoachSessionStore(db=db).load("s2", "owner_b") is None


class TestRestartSurvival:
    def test_transcript_survives_and_continues_across_a_restart(self) -> None:
        client = _as("coach_alice")
        sid = _start(client)
        first = client.post(f"{_BASE}/{sid}/message", json={"text": "I feel anxious"})
        assert first.status_code == 200
        assert "response" in first.json()

        _restart()

        # The conversation is hydrated from the store and continues.
        second = _as("coach_alice").post(f"{_BASE}/{sid}/message", json={"text": "help me focus"})
        assert "response" in second.json()

        # The full transcript survived: greeting + (user+coach) x2 = 5 turns.
        debrief = _as("coach_alice").get(f"{_BASE}/{sid}/debrief").json()
        assert debrief["messages"] == 5

    def test_debrief_read_survives_a_restart(self) -> None:
        client = _as("coach_read")
        sid = _start(client, style="minimal")

        _restart()

        got = _as("coach_read").get(f"{_BASE}/{sid}/debrief")
        assert got.status_code == 200
        assert got.json()["messages"] == 1  # the greeting


class TestOwnerIsolation:
    def test_foreign_message_is_not_found(self) -> None:
        sid = _start(_as("iso_a"))
        _restart()
        # Bob cannot drive alice's conversation, even naming her session id.
        bob = _as("iso_b").post(f"{_BASE}/{sid}/message", json={"text": "hi"}).json()
        assert bob == {"error": "Session not found"}

    def test_foreign_debrief_read_is_404(self) -> None:
        sid = _start(_as("iso2_a"))
        _restart()
        assert _as("iso2_b").get(f"{_BASE}/{sid}/debrief").status_code == 404
        # Alice's row is intact.
        assert _rows()[("session", sid)] == "iso2_a"

    def test_row_carries_the_owner(self) -> None:
        sid = _start(_as("iso_row"))
        assert _rows() == {("session", sid): "iso_row"}


class TestBrainCoachPrimitives:
    """The pure hooks persistence composes with — no database here."""

    def test_has_and_restore_session(self) -> None:
        source = BrainCoach()
        original = source.start_session("alice", CoachingStyle.EDUCATIONAL)

        fresh = BrainCoach()
        assert fresh.has_session(original.session_id) is False
        fresh.restore_session(original)
        assert fresh.has_session(original.session_id) is True
        assert fresh.get_session(original.session_id) is original
