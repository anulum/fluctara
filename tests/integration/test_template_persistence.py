# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol-template Session Persistence Tests
"""Restart-survival contract for guided protocol-template sessions.

Pins the Tier 4.2 conversion of ``_ACTIVE_TEMPLATE_SESSIONS`` onto the ORM store
(engine ``"protocol_templates"``): a guided session — its current phase index,
phase clock and status — survives a process restart (simulated by clearing the
module-global working set over the same database); the row is owner-scoped so
one account cannot read, advance or stop another's session (no existence
oracle); advancing to completion and stopping persist their terminal status; the
stored row shape (engine/entity/owner column) is pinned; and concurrent writers
collapse to a single upserted row.
"""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import fluctara.protocols.templates as templates
from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token
from fluctara.protocols.template_persistence import TemplateSessionStore
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/protocols"
_PROTOCOL = "deep_sleep_induction"  # 3 phases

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
    """Empty database and empty in-memory working set per test."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    templates._ACTIVE_TEMPLATE_SESSIONS.clear()
    yield
    templates._ACTIVE_TEMPLATE_SESSIONS.clear()


def _as(uid: str) -> TestClient:
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return client


def _restart() -> None:
    """Drop the in-memory working set; the database is the only surviving state."""
    templates._ACTIVE_TEMPLATE_SESSIONS.clear()


def _rows() -> dict[tuple[str, str], str | None]:
    with _TestSession() as db:
        q = db.query(GenericStore).filter(GenericStore.engine == "protocol_templates")
        return {(r.entity_type, r.entity_id): r.user_id for r in q.all()}


def _start(client: TestClient, protocol: str = _PROTOCOL) -> dict[str, Any]:
    r = client.post(f"{_BASE}/templates/{protocol}/session/start")
    assert r.status_code == 200, r.text
    return cast("dict[str, Any]", r.json())


class TestStoreRoundTrip:
    def test_save_and_load(self) -> None:
        session = {
            "session_id": "s1",
            "user_id": "srt_a",
            "protocol_id": _PROTOCOL,
            "status": "active",
            "current_phase_index": 0,
        }
        with _TestSession() as db:
            TemplateSessionStore(db=db).save(session)
        with _TestSession() as db:
            loaded = TemplateSessionStore(db=db).load("s1", "srt_a")
        assert loaded == session

    def test_foreign_owner_loads_none(self) -> None:
        with _TestSession() as db:
            TemplateSessionStore(db=db).save(
                {"session_id": "s2", "user_id": "owner_a", "status": "active"}
            )
        with _TestSession() as db:
            assert TemplateSessionStore(db=db).load("s2", "owner_b") is None


class TestRestartSurvival:
    def test_session_and_phase_survive_a_restart(self) -> None:
        client = _as("tpl_alice")
        started = _start(client)
        sid = started["session_id"]
        advanced = client.post(f"{_BASE}/templates/session/{sid}/next").json()
        assert advanced["current_phase_index"] == 1

        _restart()

        got = _as("tpl_alice").get(f"{_BASE}/templates/session/{sid}").json()
        assert got["session_id"] == sid
        assert got["current_phase_index"] == 1
        assert got["status"] == "active"

    def test_advance_to_completion_survives(self) -> None:
        client = _as("tpl_done")
        sid = _start(client)["session_id"]
        # 3 phases: two advances move through them, the third completes.
        client.post(f"{_BASE}/templates/session/{sid}/next")
        client.post(f"{_BASE}/templates/session/{sid}/next")
        completed = client.post(f"{_BASE}/templates/session/{sid}/next").json()
        assert completed["status"] == "completed"

        _restart()

        got = _as("tpl_done").get(f"{_BASE}/templates/session/{sid}").json()
        assert got["status"] == "completed"

    def test_stop_after_restart_persists(self) -> None:
        client = _as("tpl_stop")
        sid = _start(client)["session_id"]

        _restart()
        stopped = _as("tpl_stop").post(f"{_BASE}/templates/session/{sid}/stop").json()
        assert stopped["status"] == "stopped"
        # Re-read over yet another restart: the stopped status is durable.
        _restart()
        got = _as("tpl_stop").get(f"{_BASE}/templates/session/{sid}").json()
        assert got["status"] == "stopped"


class TestOwnerIsolation:
    def test_foreign_owner_cannot_read_advance_or_stop(self) -> None:
        sid = _start(_as("own_a"))["session_id"]
        _restart()
        bob = _as("own_b")
        assert bob.get(f"{_BASE}/templates/session/{sid}").status_code == 404
        assert bob.post(f"{_BASE}/templates/session/{sid}/next").status_code == 404
        assert bob.post(f"{_BASE}/templates/session/{sid}/stop").status_code == 404
        # A's row is untouched (still active).
        assert _rows()[("session", sid)] == "own_a"

    def test_row_carries_the_owner(self) -> None:
        sid = _start(_as("own_row"))["session_id"]
        assert _rows() == {("session", sid): "own_row"}

    def test_unknown_protocol_is_404_and_persists_nothing(self) -> None:
        r = _as("own_x").post(f"{_BASE}/templates/no_such_protocol/session/start")
        assert r.status_code == 404
        assert _rows() == {}


class TestConcurrency:
    def test_concurrent_saves_collapse_to_one_row(self, tmp_path: Path) -> None:
        db_file = tmp_path / "templates.db"
        file_engine = create_engine(
            sqlite_url_for_path(db_file), connect_args={"check_same_thread": False}
        )
        Base.metadata.create_all(bind=file_engine)
        file_session = sessionmaker(bind=file_engine, autoflush=False, expire_on_commit=False)
        session = {
            "session_id": "conc",
            "user_id": "u",
            "status": "active",
            "current_phase_index": 0,
        }

        def _save(i: int) -> None:
            with file_session() as db:
                s = dict(session, current_phase_index=i)
                TemplateSessionStore(db=db).save(s)

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(_save, range(32)))

        with file_session() as db:
            count = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == "protocol_templates",
                    GenericStore.entity_id == "conc",
                )
                .count()
            )
        assert count == 1
