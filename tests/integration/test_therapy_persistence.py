# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Therapy Suite Persistence Round-Trip Tests
"""Restart-survival round-trips for the ORM-backed therapy suite.

The point of the wiring: a mental-health conversation, the user's therapy
profile, mood diary and scored standardised assessments written through the
HTTP routes must land in the ORM ``GenericStore`` (engine ``"therapy"``) and
be served back by a *different* ``TherapySuite`` on a *different* session
bound to the same database — the situation after a process restart. The
former module-global in-memory suite lost every conversation, mood entry and
assessment score on each restart/redeploy — for a therapeutic surface that
is not an inconvenience but a broken care record.

Entity model pinned here: a ``session`` row per conversation (owner on the
``user_id`` column — a foreign session folds into the same 404 a missing one
yields), a ``profile`` row per user, an ``outcome`` row per user; message
processing runs its whole analyse-append-advance step inside the atomic
``_mutate``, so concurrent messages all land.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.therapy.suite import TherapySuite

_BASE = "/api/v1/therapy"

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


def _as(uid: str) -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return c


class TestRestartSurvival:
    def test_conversation_survives_and_continues_after_a_restart(self) -> None:
        alice = _as("alice-th")
        sid = alice.post(f"{_BASE}/session/start", json={"framework": "cbt"}).json()["id"]
        r = alice.post(f"{_BASE}/session/{sid}/message", json={"text": "I feel anxious today"})
        assert r.status_code == 200, r.text
        assert r.json()["session_phase"] == "check_in"

        # "Restart": a brand-new suite on a brand-new session, same database.
        with _TestSession() as fresh_db:
            revived = TherapySuite(db=fresh_db)
            stored = revived.get_session(sid, "alice-th")
            # greeting + user message + assistant reply
            assert len(stored["messages"]) == 3
            assert stored["emotional_trajectory"] == ["stressed"]
            # The conversation CONTINUES from the persisted phase.
            follow_up = revived.process_message(sid, "I want to work on sleep", "alice-th")
            assert follow_up["session_phase"] == "exploration"
            assert len(revived.get_session(sid, "alice-th")["messages"]) == 5

    def test_end_survives_a_restart(self) -> None:
        alice = _as("alice-th")
        sid = alice.post(f"{_BASE}/session/start", json={"framework": "act"}).json()["id"]
        r = alice.post(f"{_BASE}/session/{sid}/end")
        assert r.status_code == 200, r.text

        with _TestSession() as fresh_db:
            stored = TherapySuite(db=fresh_db).get_session(sid, "alice-th")
        assert stored["ended_at"] is not None
        assert stored["phase"] == "closing"

    def test_profile_and_mood_diary_survive_a_restart(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        """Exercise the authenticated report path with an explicit biometric choice."""
        grant_biometrics("alice-th")
        alice = _as("alice-th")
        alice.post(f"{_BASE}/session/start", json={"framework": "cbt"})
        alice.patch(f"{_BASE}/profile", json={"goals": ["sleep better"]})
        for score in (4, 7):
            r = alice.post(
                f"{_BASE}/mood/entry",
                json={"score": score, "energy": 5, "anxiety": 4, "sleep_hours": 7.0},
            )
            assert r.status_code == 200, r.text

        with _TestSession() as fresh_db:
            revived = TherapySuite(db=fresh_db)
            profile = revived.get_profile("alice-th")
            assert profile["session_count"] == 1
            assert profile["goals"] == ["sleep better"]
            entries = revived.get_mood_entries("alice-th")
            assert [e["score"] for e in entries] == [4, 7]
            assert revived.get_mood_summary("alice-th")["entries"] == 2

    def test_assessment_scores_survive_and_trend_after_a_restart(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        """Exercise the authenticated report path with an explicit biometric choice."""
        grant_biometrics("alice-th")
        alice = _as("alice-th")
        for responses in ([2] * 9, [1] * 9):  # PHQ-9 total 18 then 9 — improving
            r = alice.post(f"{_BASE}/assessments/phq9/score", json={"responses": responses})
            assert r.status_code == 200, r.text

        with _TestSession() as fresh_db:
            progress = TherapySuite(db=fresh_db).outcomes.get_progress("alice-th", "phq9")
        assert progress["trend"] == "improving"
        assert progress["delta"] == -9
        assert [e["score"] for e in progress["entries"]] == [18, 9]


class TestOwnerScoping:
    def test_re_pointed_owner_column_folds_into_not_found(self) -> None:
        alice = _as("alice-th")
        sid = alice.post(f"{_BASE}/session/start", json={"framework": "cbt"}).json()["id"]

        # The scoping decision must sit on the column, not on the payload.
        with _TestSession() as db:
            row = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == "therapy",
                    GenericStore.entity_type == "session",
                    GenericStore.entity_id == sid,
                )
                .one()
            )
            row.user_id = "mallory"
            db.commit()

        assert alice.get(f"{_BASE}/session/{sid}").status_code == 404
        assert alice.post(f"{_BASE}/session/{sid}/message", json={"text": "hi"}).status_code == 404
        assert alice.post(f"{_BASE}/session/{sid}/end").status_code == 404


class TestVanishMidMutate:
    def test_message_and_end_vanishing_mid_mutate_are_404(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The ownership gate passes, then the session vanishes before the
        # atomic write lands — both routes fold the race into the same 404 a
        # missing id yields.
        alice = _as("alice-th")
        sid = alice.post(f"{_BASE}/session/start", json={"framework": "cbt"}).json()["id"]
        monkeypatch.setattr(TherapySuite, "_mutate", lambda self, *a, **k: None)
        assert alice.post(f"{_BASE}/session/{sid}/message", json={"text": "hi"}).status_code == 404
        assert alice.post(f"{_BASE}/session/{sid}/end").status_code == 404


class TestStoreShape:
    def test_rows_present_with_expected_kinds_and_owner(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        """Exercise the authenticated report path with an explicit biometric choice."""
        grant_biometrics("alice-th")
        alice = _as("alice-th")
        sid = alice.post(f"{_BASE}/session/start", json={"framework": "cbt"}).json()["id"]
        alice.post(
            f"{_BASE}/mood/entry",
            json={"score": 6, "energy": 6, "anxiety": 3, "sleep_hours": 7.5},
        )
        alice.post(f"{_BASE}/assessments/gad7/score", json={"responses": [1] * 7})

        with _TestSession() as db:
            rows = {
                (r.entity_type, r.entity_id): r.user_id
                for r in db.query(GenericStore).filter(GenericStore.engine == "therapy").all()
            }
        assert rows == {
            ("session", sid): "alice-th",
            ("profile", "alice-th"): "alice-th",
            ("outcome", "alice-th"): "alice-th",
        }


class TestConcurrentMessages:
    def test_concurrent_messages_all_land(self, tmp_path: Path) -> None:
        # Store-level pin on a FILE-backed database with one session per
        # thread: the whole analyse-append-advance step runs under the
        # session's stripe lock, so eight concurrent messages serialise and
        # every one of them lands — the former in-memory `list.append` on a
        # shared dataclass could lose messages under a race.
        engine = create_engine(sqlite_url_for_path(f"{tmp_path}/therapy.db"))
        Base.metadata.create_all(bind=engine)
        session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

        with session_factory() as db:
            sid = TherapySuite(db=db).start_session("worker", "cbt")["id"]

        def _message(i: int) -> None:
            with session_factory() as db:
                TherapySuite(db=db).process_message(sid, f"message {i}", "worker")

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(_message, range(8)))

        with session_factory() as db:
            stored = TherapySuite(db=db).get_session(sid, "worker")
        # greeting + 8 × (user message + assistant reply)
        assert len(stored["messages"]) == 17
        assert len(stored["emotional_trajectory"]) == 8
