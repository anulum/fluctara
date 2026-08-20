# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Gamification ORM Engine
"""Tests for the ORM-backed gamification store.

Covers progression (XP with level-up, coins, streak with best tracking),
achievements, skill-node unlocking, the challenge lifecycle with idempotent
join and progress, the global and friends leaderboards, rewards and the
summary, and the KeyError raises on missing challenges, purchases and
lookups. Each test runs against a fresh in-memory SQLite database via the
PersistentEngineMixin.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from fluctara.db.models import Base
from fluctara.gamification.orm_store import ORMGamificationStore
from tests.unit._perf_budget import perf_budget


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _engine() -> ORMGamificationStore:
    return ORMGamificationStore(db=_db())


def _file_sessionmaker(tmp_path: Path) -> sessionmaker[Session]:
    """WAL file-backed session factory for multi-threaded engine instances."""
    engine = create_engine(
        f"sqlite:///{tmp_path / 'gam.db'}",
        connect_args={"check_same_thread": False},
        poolclass=NullPool,
    )

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn: Any, _record: Any) -> None:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.close()

    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def _run_concurrently(workers: int, work: Callable[[int], None]) -> None:
    """Release ``workers`` threads from a shared barrier to maximise contention."""
    barrier = threading.Barrier(workers)
    errors: list[BaseException] = []

    def runner(index: int) -> None:
        barrier.wait()
        try:
            work(index)
        except BaseException as exc:  # noqa: BLE001 — surfaced via assertion
            errors.append(exc)

    threads = [threading.Thread(target=runner, args=(i,)) for i in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors, errors


class TestORMGamificationProgress:
    def test_progress_defaults_and_persistence(self) -> None:
        eng = _engine()
        p = eng.get_progress("u1")
        assert p["xp"] == 0
        assert p["level"] == 1
        # Second call loads the persisted record.
        assert eng.get_progress("u1")["user_id"] == "u1"

    def test_add_xp_levels_up(self) -> None:
        eng = _engine()
        eng.add_xp("u1", 500)
        p = eng.add_xp("u1", 600)
        assert p["xp"] == 1100
        assert p["level"] == 2

    def test_add_coins(self) -> None:
        eng = _engine()
        assert eng.add_coins("u1", 100)["coins"] == 100

    def test_update_streak_tracks_best(self) -> None:
        eng = _engine()
        eng.update_streak("u1")
        p = eng.update_streak("u1")
        assert p["streak_days"] == 2
        assert p["streak_best"] == 2

    def test_update_streak_keeps_higher_best(self) -> None:
        # Defensive branch: a prior best survives a lower current streak.
        eng = _engine()
        p = eng.get_progress("u1")
        p["streak_best"] = 10
        p["streak_days"] = 0
        eng._store("progress", "u1", p, user_id="u1")
        result = eng.update_streak("u1")
        assert result["streak_days"] == 1
        assert result["streak_best"] == 10


class TestORMGamificationAchievements:
    def test_achievements(self) -> None:
        eng = _engine()
        assert eng.check_achievements("u1", {}) == []
        assert eng.get_all_achievements() == []
        eng.award_achievement("u1", "a1", "First")
        assert len(eng.get_achievements("u1")) == 1
        assert len(eng.get_user_achievements("u1", {})) == 1

    def test_skill_tree_catalogue_and_node_unlock(self) -> None:
        eng = _engine()
        assert eng.get_tree("unknown", []) is None
        focus = eng.get_tree("focus", [])
        assert focus is not None
        assert next(node for node in focus if node["id"] == "focus_1")["available"] is True

        eng.add_xp("u1", 200)
        p = eng.get_progress("u1")
        result = eng.unlock_node("u1", "focus_1", p)
        assert result["unlocked"] is True
        assert result["progress"]["xp"] == 100
        assert result["progress"]["skill_nodes_unlocked"] == ["focus_1"]

        # Re-unlocking is rejected and leaves the persisted progression intact.
        again = eng.unlock_node("u1", "focus_1", result["progress"])
        assert again["error"] == "already_unlocked"
        assert again["progress"]["skill_nodes_unlocked"] == ["focus_1"]

        with pytest.raises(KeyError, match="Unknown node"):
            eng.unlock_node("u1", "unknown", again["progress"])


class TestORMGamificationChallenges:
    def test_challenge_lifecycle(self) -> None:
        eng = _engine()
        c = eng.create_challenge({"name": "T", "goal": {"target": 10}})
        cid = c["challenge_id"]
        assert eng.join_challenge(cid, "u1")["participants"] == ["u1"]
        # Idempotent join.
        assert eng.join_challenge(cid, "u1")["participants"].count("u1") == 1
        updated = eng.update_challenge_progress(cid, "u1", 5.0)
        assert updated["progress"]["u1"] == 5.0
        assert len(eng.list_active_challenges()) == 1
        assert eng.get_challenge(cid)["challenge_id"] == cid

    def test_challenge_not_found_raises(self) -> None:
        eng = _engine()
        with pytest.raises(KeyError):
            eng.join_challenge("bad", "u")
        with pytest.raises(KeyError):
            eng.update_challenge_progress("bad", "u", 1)
        with pytest.raises(KeyError):
            eng.get_challenge("bad")


class TestORMGamificationLeaderboard:
    def test_global_leaderboard_sorted(self) -> None:
        eng = _engine()
        eng.update_leaderboard("u1", "xp", 300)
        eng.update_leaderboard("u2", "xp", 900)
        board = eng.get_global_leaderboard()
        assert board[0]["user_id"] == "u2"

    def test_friends_leaderboard(self) -> None:
        eng = _engine()
        eng.update_leaderboard("u1", "xp", 100)
        eng.update_leaderboard("u2", "xp", 200)
        eng.update_leaderboard("u3", "xp", 300)
        eng.add_friend("u1", "u2")
        board = eng.get_friends_leaderboard("u1")
        ids = {e["user_id"] for e in board}
        assert ids == {"u1", "u2"}

    def test_rewards_and_summary(self) -> None:
        eng = _engine()
        assert eng.get_unlockables([]) == []
        assert eng.get_partner_rewards() == []
        assert eng.redeem("u1", "r1")["redeemed"] is True
        eng.award_achievement("u1", "a1", "First")
        summary = eng.get_summary("u1")
        assert summary["achievements_count"] == 1

    def test_purchase_not_found_raises(self) -> None:
        eng = _engine()
        with pytest.raises(KeyError):
            eng.purchase("u1", "bad", 100)

    def test_purchase_existing_item(self) -> None:
        eng = _engine()
        eng._store("unlockable", "item1", {"id": "item1", "cost": 50})
        result = eng.purchase("u1", "item1", 100)
        assert result["purchased"] is True
        assert result["unlock_id"] == "item1"


class TestORMGamificationConcurrency:
    """Concurrent awards on the persistent path must not lose increments."""

    def test_concurrent_add_xp_keeps_every_increment(self, tmp_path: Path) -> None:
        maker = _file_sessionmaker(tmp_path)
        workers, awards, step = 16, 20, 10

        def work(_i: int) -> None:
            eng = ORMGamificationStore(db=maker())
            for _ in range(awards):
                eng.add_xp("u1", step)

        _run_concurrently(workers, work)
        final = ORMGamificationStore(db=maker()).get_progress("u1")
        assert final["xp"] == workers * awards * step
        assert final["level"] == 1 + final["xp"] // 1000

    def test_concurrent_streak_tracks_exact_count(self, tmp_path: Path) -> None:
        maker = _file_sessionmaker(tmp_path)
        workers, bumps = 12, 15

        def work(_i: int) -> None:
            eng = ORMGamificationStore(db=maker())
            for _ in range(bumps):
                eng.update_streak("u1")

        _run_concurrently(workers, work)
        final = ORMGamificationStore(db=maker()).get_progress("u1")
        assert final["streak_days"] == workers * bumps
        assert final["streak_best"] == workers * bumps

    def test_concurrent_join_collects_all_participants(self, tmp_path: Path) -> None:
        maker = _file_sessionmaker(tmp_path)
        cid = ORMGamificationStore(db=maker()).create_challenge({"name": "C"})["challenge_id"]

        def work(i: int) -> None:
            ORMGamificationStore(db=maker()).join_challenge(cid, f"u{i}")

        _run_concurrently(20, work)
        participants = ORMGamificationStore(db=maker()).get_challenge(cid)["participants"]
        assert sorted(participants) == sorted(f"u{i}" for i in range(20))

    def test_concurrent_challenge_progress_sums_exactly(self, tmp_path: Path) -> None:
        maker = _file_sessionmaker(tmp_path)
        cid = ORMGamificationStore(db=maker()).create_challenge({"name": "C"})["challenge_id"]
        workers, steps = 10, 10

        def work(_i: int) -> None:
            eng = ORMGamificationStore(db=maker())
            for _ in range(steps):
                eng.update_challenge_progress(cid, "u1", 1.0)

        _run_concurrently(workers, work)
        progress = ORMGamificationStore(db=maker()).get_challenge(cid)["progress"]
        assert progress["u1"] == float(workers * steps)


class TestORMGamificationPerformance:
    """XP awards and leaderboard updates persist on the gamification path."""

    def test_xp_and_leaderboard_budget(self) -> None:
        eng = _engine()
        start = time.perf_counter()
        for i in range(300):
            eng.add_xp(f"u{i}", 50)
            eng.update_leaderboard(f"u{i}", "xp", float(i))
        eng.get_global_leaderboard(limit=50)
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"gamification orm too slow: {elapsed:.3f}s"
