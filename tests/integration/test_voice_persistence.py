# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Voice Command History Persistence Round-Trip Tests
"""Restart-survival round-trip for the ORM-backed ``/api/v1/voice`` history.

The point of Tier 4.1 wiring: the voice command history written through the HTTP
routes must land in the ORM ``GenericStore`` (engine ``"voice"``) and be served
back by a *different* ``VoiceCommandParser`` instance on a *different* session
bound to the same database — the situation after a process restart. The former
module-global in-memory parser lost the log on every restart.

The history is a single shared, process-wide log (the surface carries no
account), so it is stored as one ``history`` entity keyed by a constant with a
NULL owner column; ``clear`` resets it. Pattern matching, wake-word detection and
the catalogues are stateless and are not persisted.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.voice.commands import VoiceCommandParser

_BASE = "/api/v1/voice"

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
def _fresh_db() -> Iterator[None]:
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _client() -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token('voice-user', _AUTH_SECRET)}"
    return c


class TestRestartSurvival:
    def test_history_survives_a_restart_in_order(self) -> None:
        c = _client()
        c.post(f"{_BASE}/command", json={"text": "start session"})
        c.post(f"{_BASE}/command", json={"text": "set volume to 7"})

        # "Restart": a brand-new parser on a brand-new session, same database.
        with _TestSession() as fresh_db:
            revived = VoiceCommandParser(db=fresh_db).get_history()
        assert [h["intent"] for h in revived] == ["start_session", "set_volume"]
        assert revived[1]["params"] == {"level": "7"}

    def test_clear_survives_a_restart(self) -> None:
        c = _client()
        c.post(f"{_BASE}/command", json={"text": "pause"})
        cleared = c.delete(f"{_BASE}/history")
        assert cleared.json() == {"cleared": 1}

        with _TestSession() as fresh_db:
            assert VoiceCommandParser(db=fresh_db).get_history() == []

    def test_history_is_one_shared_entity_with_null_owner(self) -> None:
        c = _client()
        c.post(f"{_BASE}/command", json={"text": "start session"})
        c.post(f"{_BASE}/command", json={"text": "pause"})
        with _TestSession() as db:
            rows = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == "voice",
                    GenericStore.entity_type == "history",
                )
                .all()
            )
        # Exactly one row (the whole log is one entity), and it is unowned.
        assert len(rows) == 1
        assert rows[0].user_id is None

    def test_history_is_shared_across_callers(self) -> None:
        """No per-user scoping: a second caller sees the same shared log."""
        _client().post(f"{_BASE}/command", json={"text": "start session"})
        other = TestClient(_app)
        other.headers["Authorization"] = f"Bearer {create_token('other-voice', _AUTH_SECRET)}"
        assert len(other.get(f"{_BASE}/history").json()["history"]) == 1

    def test_limit_returns_the_most_recent(self) -> None:
        c = _client()
        for text in ("play", "pause", "stop"):
            c.post(f"{_BASE}/command", json={"text": text})
        recent = c.get(f"{_BASE}/history", params={"limit": 2}).json()["history"]
        assert [h["raw_text"] for h in recent] == ["pause", "stop"]
