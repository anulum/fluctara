# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Expansion Persistence Round-Trip Tests
"""Restart-survival round-trip for the ORM-backed ``/api/v1/expansion`` surface.

The point of Tier 4.1 wiring: a clinical expansion session — its pain/anxiety
score series and outcome notes — written through the HTTP routes must land in
the ORM ``GenericStore`` (engine ``"expansion"``) and be served back by a
*different* ``ExpansionSuite`` instance on a *different* session bound to the
same database — the situation after a process restart. The former module-global
in-memory suite lost everything. Also pins that the owner lives in the store's
``user_id`` column and that score appends and the stop transition persist.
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
from fluctara.expansion.suite import ExpansionSuite
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/expansion"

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


def _as(user_id: str) -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


class TestRestartSurvival:
    def test_session_and_scores_survive_a_restart(self) -> None:
        alice = _as("alice-x")
        sid = alice.post(f"{_BASE}/sessions/start", json={"protocol": "pain_gate"}).json()[
            "session_id"
        ]
        alice.post(f"{_BASE}/sessions/{sid}/pain", json={"score": 7})
        alice.post(f"{_BASE}/sessions/{sid}/pain", json={"score": 4})
        alice.post(f"{_BASE}/sessions/{sid}/anxiety", json={"score": 5})

        # "Restart": a brand-new suite on a brand-new session, same database.
        with _TestSession() as fresh_db:
            revived = ExpansionSuite(db=fresh_db).get_session(sid, user_id="alice-x")
        assert revived is not None
        assert revived["pain_scores"] == [7, 4]
        assert revived["anxiety_scores"] == [5]

    def test_stop_persists_notes_and_end_time(self) -> None:
        alice = _as("alice-x")
        sid = alice.post(f"{_BASE}/sessions/start", json={"protocol": "ptsd_bilateral"}).json()[
            "session_id"
        ]
        stopped = alice.post(f"{_BASE}/sessions/{sid}/stop?notes=calmer").json()
        assert stopped["ended_at"] is not None
        assert stopped["outcome_notes"] == "calmer"

        with _TestSession() as fresh_db:
            revived = ExpansionSuite(db=fresh_db).get_session(sid, user_id="alice-x")
        assert revived is not None
        assert revived["ended_at"] is not None
        assert revived["outcome_notes"] == "calmer"

    def test_owner_lives_in_the_store_column(self) -> None:
        alice = _as("alice-x")
        sid = alice.post(f"{_BASE}/sessions/start", json={"protocol": "pain_gate"}).json()[
            "session_id"
        ]
        with _TestSession() as db:
            row = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == "expansion",
                    GenericStore.entity_type == "session",
                    GenericStore.entity_id == sid,
                )
                .one()
            )
            assert row.user_id == "alice-x"

    def test_listing_is_owner_scoped_and_ordered_newest_first(self) -> None:
        alice = _as("alice-x")
        first = alice.post(f"{_BASE}/sessions/start", json={"protocol": "pain_gate"}).json()[
            "session_id"
        ]
        second = alice.post(f"{_BASE}/sessions/start", json={"protocol": "autism_sensory"}).json()[
            "session_id"
        ]
        _as("mallory-x").post(f"{_BASE}/sessions/start", json={"protocol": "pain_gate"})

        listed = alice.get(f"{_BASE}/sessions").json()["sessions"]
        ids = [s["session_id"] for s in listed]
        # Only alice's two sessions, newest first.
        assert ids == [second, first]

    def test_foreign_access_is_indistinguishable_from_missing(self) -> None:
        alice = _as("alice-x")
        sid = alice.post(f"{_BASE}/sessions/start", json={"protocol": "pain_gate"}).json()[
            "session_id"
        ]
        mallory = _as("mallory-x")
        assert mallory.get(f"{_BASE}/sessions/{sid}").status_code == 404
        assert mallory.post(f"{_BASE}/sessions/{sid}/pain", json={"score": 9}).status_code == 404
        assert mallory.post(f"{_BASE}/sessions/{sid}/stop").status_code == 404
        assert mallory.get(f"{_BASE}/sessions").json()["sessions"] == []
        # The owner's session is untouched by the foreign probes.
        assert alice.get(f"{_BASE}/sessions/{sid}").json()["pain_scores"] == []
