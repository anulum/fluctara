# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Sleep ORM Engine
"""Tests for the ORM-backed sleep store.

Covers the sleep-session lifecycle with stage updates and a scored end, the
stop alias and session listing, circadian profiles with the recommendation
across all day phases, the lucid-dream session lifecycle with cue sending and
report capture, and the not-found returns across stage update, session end,
cue and dream stop. Each test runs against a fresh in-memory SQLite database.
"""

from __future__ import annotations

import time

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base
from fluctara.sleep.orm_store import ORMSleepStore
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _engine() -> ORMSleepStore:
    return ORMSleepStore(db=_db())


class TestORMSleepSessions:
    def test_session_lifecycle(self) -> None:
        eng = _engine()
        s = eng.start_sleep_session("n3")
        sid = s["session_id"]
        eng.update_stage(sid, "n3", 30.0)
        eng.update_stage(sid, "rem", 20.0)
        ended = eng.end_sleep_session(sid)
        assert must(ended)["sleep_score"] > 0
        assert eng.get_sleep_session(sid) is not None
        assert len(eng.list_sleep_sessions()) == 1

    def test_stop_alias(self) -> None:
        eng = _engine()
        s = eng.start_sleep_session()
        assert eng.stop_sleep_session(s["session_id"]) is not None

    def test_update_stage_other_stage(self) -> None:
        # A non-deep, non-REM stage updates current_stage without the minute tallies.
        eng = _engine()
        s = eng.start_sleep_session()
        result = eng.update_stage(s["session_id"], "light", 15.0)
        assert must(result)["current_stage"] == "light"

    def test_session_not_found(self) -> None:
        eng = _engine()
        assert eng.update_stage("bad", "n3") is None
        assert eng.end_sleep_session("bad") is None

    def test_owner_scoped_session_load(self) -> None:
        # An owner-scoped session loads for its owner and folds a foreign owner
        # into the same None a missing id returns (foreign == missing).
        eng = _engine()
        sid = eng.start_sleep_session("n3", owner="u1")["session_id"]
        assert eng.get_sleep_session(sid, owner="u1") is not None
        assert eng.get_sleep_session(sid, owner="stranger") is None


class TestORMSleepCircadian:
    def test_profile_and_recommendation(self) -> None:
        eng = _engine()
        eng.set_circadian_profile("u1", "early")
        assert eng.get_circadian_profile("u1") is not None
        rec = eng.get_circadian_recommendation("u1", 8)
        assert "protocol" in rec

    def test_recommendation_all_phases(self) -> None:
        eng = _engine()
        eng.set_circadian_profile("u1", "intermediate", "07:00", "23:00")
        for hour in (7, 12, 16, 21, 2):
            rec = eng.get_circadian_recommendation("u1", hour)
            assert "phase" in rec

    def test_recommendation_without_profile_creates_default(self) -> None:
        # No stored profile → a default profile is created on the fly.
        rec = _engine().get_circadian_recommendation("nouser", 8)
        assert "phase" in rec


class TestORMSleepDreams:
    def test_dream_lifecycle(self) -> None:
        eng = _engine()
        d = eng.start_dream_session("lucid_induction")
        sid = d["session_id"]
        assert eng.send_lucidity_cue(sid) is not None
        stopped = eng.stop_dream_session(sid, "flew over mountains")
        assert stopped is not None
        assert len(eng.list_dream_sessions()) == 1

    def test_dream_not_found(self) -> None:
        eng = _engine()
        assert eng.send_lucidity_cue("bad") is None
        assert eng.stop_dream_session("bad") is None


class TestORMSleepPerformance:
    """Stage updates persist on the live sleep-tracking path."""

    def test_stage_update_budget(self) -> None:
        eng = _engine()
        s = eng.start_sleep_session()
        sid = s["session_id"]
        start = time.perf_counter()
        for i in range(300):
            eng.update_stage(sid, "n3", float(i % 90))
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"sleep orm too slow: {elapsed:.3f}s"
