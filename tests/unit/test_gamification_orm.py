# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Gamification ORM Engine
"""Tests for the ORM-backed gamification engine.

Covers progression (XP with level-up, coins, streak with best tracking),
achievements, skill-node unlocking, the challenge lifecycle with idempotent
join and progress, the global and friends leaderboards, rewards and the
summary, and the KeyError raises on missing challenges, purchases and
lookups. Each test runs against a fresh in-memory SQLite database via the
PersistentEngineMixin.
"""

from __future__ import annotations

import time

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base
from fluctara.gamification.orm_engine import ORMGamificationEngine


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _engine() -> ORMGamificationEngine:
    return ORMGamificationEngine(db=_db())


class TestORMGamificationProgress:
    def test_progress_defaults_and_persistence(self):
        eng = _engine()
        p = eng.get_progress("u1")
        assert p["xp"] == 0
        assert p["level"] == 1
        # Second call loads the persisted record.
        assert eng.get_progress("u1")["user_id"] == "u1"

    def test_add_xp_levels_up(self):
        eng = _engine()
        eng.add_xp("u1", 500)
        p = eng.add_xp("u1", 600)
        assert p["xp"] == 1100
        assert p["level"] == 2

    def test_add_coins(self):
        eng = _engine()
        assert eng.add_coins("u1", 100)["coins"] == 100

    def test_update_streak_tracks_best(self):
        eng = _engine()
        eng.update_streak("u1")
        p = eng.update_streak("u1")
        assert p["streak_days"] == 2
        assert p["streak_best"] == 2

    def test_update_streak_keeps_higher_best(self):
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
    def test_achievements(self):
        eng = _engine()
        assert eng.check_achievements("u1", {}) == []
        assert eng.get_all_achievements() == []
        eng.award_achievement("u1", "a1", "First")
        assert len(eng.get_achievements("u1")) == 1
        assert len(eng.get_user_achievements("u1", {})) == 1

    def test_skill_node_unlock(self):
        eng = _engine()
        p = eng.get_progress("u1")
        assert eng.get_tree("core", []) == []
        result = eng.unlock_node("u1", "node1", p)
        assert result["unlocked"] == "node1"
        # Idempotent re-unlock keeps a single entry.
        again = eng.unlock_node("u1", "node1", result["progress"])
        assert again["progress"]["skill_nodes_unlocked"].count("node1") == 1


class TestORMGamificationChallenges:
    def test_challenge_lifecycle(self):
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

    def test_challenge_not_found_raises(self):
        eng = _engine()
        with pytest.raises(KeyError):
            eng.join_challenge("bad", "u")
        with pytest.raises(KeyError):
            eng.update_challenge_progress("bad", "u", 1)
        with pytest.raises(KeyError):
            eng.get_challenge("bad")


class TestORMGamificationLeaderboard:
    def test_global_leaderboard_sorted(self):
        eng = _engine()
        eng.update_leaderboard("u1", "xp", 300)
        eng.update_leaderboard("u2", "xp", 900)
        board = eng.get_global_leaderboard()
        assert board[0]["user_id"] == "u2"

    def test_friends_leaderboard(self):
        eng = _engine()
        eng.update_leaderboard("u1", "xp", 100)
        eng.update_leaderboard("u2", "xp", 200)
        eng.update_leaderboard("u3", "xp", 300)
        eng.add_friend("u1", "u2")
        board = eng.get_friends_leaderboard("u1")
        ids = {e["user_id"] for e in board}
        assert ids == {"u1", "u2"}

    def test_rewards_and_summary(self):
        eng = _engine()
        assert eng.get_unlockables([]) == []
        assert eng.get_partner_rewards() == []
        assert eng.redeem("u1", "r1")["redeemed"] is True
        eng.award_achievement("u1", "a1", "First")
        summary = eng.get_summary("u1")
        assert summary["achievements_count"] == 1

    def test_purchase_not_found_raises(self):
        eng = _engine()
        with pytest.raises(KeyError):
            eng.purchase("u1", "bad", 100)

    def test_purchase_existing_item(self):
        eng = _engine()
        eng._store("unlockable", "item1", {"id": "item1", "cost": 50})
        result = eng.purchase("u1", "item1", 100)
        assert result["purchased"] is True
        assert result["unlock_id"] == "item1"


class TestORMGamificationPerformance:
    """XP awards and leaderboard updates persist on the gamification path."""

    def test_xp_and_leaderboard_budget(self):
        eng = _engine()
        start = time.perf_counter()
        for i in range(300):
            eng.add_xp(f"u{i}", 50)
            eng.update_leaderboard(f"u{i}", "xp", float(i))
        eng.get_global_leaderboard(limit=50)
        elapsed = time.perf_counter() - start
        assert elapsed < 2.0, f"gamification orm too slow: {elapsed:.3f}s"
