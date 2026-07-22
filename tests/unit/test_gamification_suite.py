# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Gamification Suite

from __future__ import annotations

import pytest

from fluctara.gamification.suite import (
    AchievementEvaluator,
    ChallengeTracker,
    GamificationSuite,
    Leaderboard,
    ProgressionTracker,
    RewardCatalog,
    SkillTreeLibrary,
    UserAchievement,
    UserProgress,
)

# -- AchievementEvaluator -------------------------------------------------------


def test_achievement_get_all_excludes_hidden() -> None:
    mgr = AchievementEvaluator()
    visible = mgr.get_all(include_hidden=False)
    all_incl = mgr.get_all(include_hidden=True)
    assert len(all_incl) > len(visible)
    assert all(not a["hidden"] for a in visible)


def test_achievement_check_sessions() -> None:
    mgr = AchievementEvaluator()
    earned = mgr.check_achievements("u1", {"total_sessions": 1})
    ids = {a["id"] for a in earned}
    assert "first_session" in ids
    assert "session_100" not in ids


def test_achievement_check_streak() -> None:
    mgr = AchievementEvaluator()
    earned = mgr.check_achievements("u1", {"current_streak": 7})
    ids = {a["id"] for a in earned}
    assert "streak_3" in ids
    assert "streak_7" in ids
    assert "streak_30" not in ids


def test_achievement_check_empty_stats() -> None:
    mgr = AchievementEvaluator()
    earned = mgr.check_achievements("u1", {})
    assert earned == []


def test_achievement_get_user_achievements() -> None:
    mgr = AchievementEvaluator()
    progress = UserProgress(
        user_id="u1",
        achievements=[
            UserAchievement(
                achievement_id="first_session",
                user_id="u1",
                earned_at="2025-01-01T00:00:00+00:00",
                progress=1.0,
            )
        ],
    )
    result = mgr.get_user_achievements("u1", progress)
    earned_map = {a["id"]: a["earned"] for a in result}
    assert earned_map["first_session"] is True
    assert earned_map["session_10"] is False
    # hidden achievement should not appear unless earned
    assert "early_adopter" not in earned_map


# -- ProgressionTracker --------------------------------------------------------


def test_progression_add_xp_level_up() -> None:
    ps = ProgressionTracker()
    result = ps.add_xp("u1", 250)
    assert result["total_xp"] == 250
    assert result["level"] == 2
    assert result["leveled_up"] is True


def test_progression_add_xp_no_level_up() -> None:
    ps = ProgressionTracker()
    result = ps.add_xp("u1", 50)
    assert result["level"] == 1
    assert result["leveled_up"] is False


def test_progression_add_coins() -> None:
    ps = ProgressionTracker()
    ps.add_coins("u1", 100)
    result = ps.add_coins("u1", 50)
    assert result["total_coins"] == 150


def test_progression_update_streak_first_activity() -> None:
    ps = ProgressionTracker()
    result = ps.update_streak("u1")
    assert result["current_streak"] == 1
    assert result["longest_streak"] == 1


def test_progression_update_streak_same_day() -> None:
    ps = ProgressionTracker()
    ps.update_streak("u1")
    result = ps.update_streak("u1")
    # same-day activity does not increment streak
    assert result["current_streak"] == 1


def test_progression_get_progress_default() -> None:
    ps = ProgressionTracker()
    progress = ps.get_progress("u1")
    assert progress.user_id == "u1"
    assert progress.level == 1
    assert progress.total_xp == 0
    assert progress.wellness_coins == 0
    assert progress.current_streak == 0


# -- SkillTreeLibrary -----------------------------------------------------------


def test_skill_tree_get_focus_tree() -> None:
    sts = SkillTreeLibrary()
    nodes = sts.get_tree("focus", [])
    assert len(nodes) >= 3
    root = next(n for n in nodes if n["id"] == "focus_1")
    assert root["available"] is True
    assert root["unlocked"] is False


def test_skill_tree_get_with_unlocked_nodes() -> None:
    sts = SkillTreeLibrary()
    nodes = sts.get_tree("focus", ["focus_1"])
    root = next(n for n in nodes if n["id"] == "focus_1")
    child = next(n for n in nodes if n["id"] == "focus_2")
    assert root["unlocked"] is True
    assert child["available"] is True
    assert child["unlocked"] is False


def test_skill_tree_unlock_node_success() -> None:
    sts = SkillTreeLibrary()
    progress = UserProgress(user_id="u1", level=1, total_xp=200)
    result = sts.unlock_node("u1", "focus_1", progress)
    assert result["unlocked"] is True
    assert "focus_1" in progress.skill_nodes_unlocked
    assert progress.total_xp == 100  # 200 - 100 xp_cost


def test_skill_tree_unlock_node_already_unlocked() -> None:
    sts = SkillTreeLibrary()
    progress = UserProgress(user_id="u1", level=1, total_xp=500, skill_nodes_unlocked=["focus_1"])
    result = sts.unlock_node("u1", "focus_1", progress)
    assert result["error"] == "already_unlocked"


def test_skill_tree_unlock_node_level_too_low() -> None:
    sts = SkillTreeLibrary()
    progress = UserProgress(user_id="u1", level=1, total_xp=500)
    result = sts.unlock_node("u1", "focus_2", progress)
    assert result["error"] == "level_too_low"


def test_skill_tree_unlock_node_missing_prerequisites() -> None:
    sts = SkillTreeLibrary()
    progress = UserProgress(user_id="u1", level=5, total_xp=500)
    result = sts.unlock_node("u1", "focus_2", progress)
    assert result["error"] == "prerequisites_missing"
    assert "focus_1" in result["missing"]


def test_skill_tree_unlock_node_insufficient_xp() -> None:
    sts = SkillTreeLibrary()
    progress = UserProgress(user_id="u1", level=1, total_xp=10)
    result = sts.unlock_node("u1", "focus_1", progress)
    assert result["error"] == "insufficient_xp"


def test_skill_tree_unlock_unknown_node() -> None:
    sts = SkillTreeLibrary()
    progress = UserProgress(user_id="u1", level=10, total_xp=9999)
    with pytest.raises(KeyError):
        sts.unlock_node("u1", "nonexistent_node", progress)


# -- ChallengeTracker ----------------------------------------------------------


def test_challenge_list_active_seeded() -> None:
    ce = ChallengeTracker()
    active = ce.list_active()
    assert len(active) >= 3


def test_challenge_create_and_get() -> None:
    ce = ChallengeTracker()
    created = ce.create_challenge({"name": "Test Challenge"})
    assert created["name"] == "Test Challenge"
    fetched = ce.get(created["id"])
    assert fetched["id"] == created["id"]


def test_challenge_join() -> None:
    ce = ChallengeTracker()
    result = ce.join("daily_7min", "u1")
    assert result["joined"] is True
    assert result["participants"] == 1
    # joining again does not duplicate
    result2 = ce.join("daily_7min", "u1")
    assert result2["participants"] == 1


def test_challenge_update_progress_and_ranking() -> None:
    ce = ChallengeTracker()
    ce.join("daily_7min", "u1")
    ce.join("daily_7min", "u2")
    ce.update_progress("daily_7min", "u1", 50.0)
    ce.update_progress("daily_7min", "u2", 80.0)
    data = ce.get("daily_7min")
    lb = data["leaderboard"]
    assert lb[0]["user_id"] == "u2"
    assert lb[0]["rank"] == 1
    assert lb[1]["user_id"] == "u1"
    assert lb[1]["rank"] == 2


def test_challenge_get_unknown_raises() -> None:
    ce = ChallengeTracker()
    with pytest.raises(KeyError):
        ce.get("nonexistent")


# -- Leaderboard -------------------------------------------------------


def test_leaderboard_update_and_get_global() -> None:
    lb = Leaderboard()
    lb.update("u1", "xp", 500)
    lb.update("u2", "xp", 1000)
    lb.update("u3", "xp", 750)
    board = lb.get_global()
    assert board[0]["user_id"] == "u2"
    assert board[0]["rank"] == 1
    assert len(board) == 3


def test_leaderboard_get_global_with_limit_offset() -> None:
    lb = Leaderboard()
    for i in range(10):
        lb.update(f"u{i}", "xp", float(i * 100))
    page = lb.get_global(limit=3, offset=2)
    assert len(page) == 3


def test_leaderboard_add_friend_and_get_friends() -> None:
    lb = Leaderboard()
    lb.update("u1", "xp", 100)
    lb.update("u2", "xp", 200)
    lb.update("u3", "xp", 300)
    lb.add_friend("u1", "u2")
    friends = lb.get_friends("u1")
    assert len(friends) == 1
    assert friends[0]["user_id"] == "u2"


def test_leaderboard_get_friends_empty() -> None:
    lb = Leaderboard()
    friends = lb.get_friends("u1")
    assert friends == []


# -- RewardCatalog --------------------------------------------------------------


def test_reward_get_unlockables() -> None:
    rs = RewardCatalog()
    items = rs.get_unlockables([])
    assert len(items) >= 4
    assert all(not u["owned"] for u in items)


def test_reward_get_unlockables_with_owned() -> None:
    rs = RewardCatalog()
    items = rs.get_unlockables(["avatar_warrior"])
    warrior = next(u for u in items if u["id"] == "avatar_warrior")
    assert warrior["owned"] is True


def test_reward_purchase_success() -> None:
    rs = RewardCatalog()
    result = rs.purchase("u1", "avatar_warrior", 500)
    assert result["success"] is True
    assert result["coins_spent"] == 200
    assert result["remaining_coins"] == 300


def test_reward_purchase_insufficient_coins() -> None:
    rs = RewardCatalog()
    result = rs.purchase("u1", "avatar_warrior", 10)
    assert result["success"] is False
    assert result["error"] == "insufficient_coins"


def test_reward_purchase_unknown_item() -> None:
    rs = RewardCatalog()
    with pytest.raises(KeyError):
        rs.purchase("u1", "nonexistent_item", 9999)


def test_reward_get_partner_rewards() -> None:
    rs = RewardCatalog()
    partners = rs.get_partner_rewards()
    assert len(partners) == 3
    ids = {r["id"] for r in partners}
    assert "partner_headspace" in ids


def test_reward_redeem() -> None:
    rs = RewardCatalog()
    result = rs.redeem("u1", "partner_headspace")
    assert result["redeemed"] is True
    assert result["user_id"] == "u1"
    assert "redeemed_at" in result


# -- GamificationSuite (facade) ----------------------------------------------


def test_gamification_engine_get_summary_defaults() -> None:
    ge = GamificationSuite()
    summary = ge.get_summary("u1")
    assert summary["user_id"] == "u1"
    assert summary["level"] == 1
    assert summary["total_xp"] == 0
    assert summary["wellness_coins"] == 0
    assert summary["current_streak"] == 0


def test_gamification_engine_properties_expose_subsystems() -> None:
    ge = GamificationSuite()
    assert isinstance(ge.achievements, AchievementEvaluator)
    assert isinstance(ge.progression, ProgressionTracker)
    assert isinstance(ge.skill_trees, SkillTreeLibrary)
    assert isinstance(ge.challenges, ChallengeTracker)
    assert isinstance(ge.leaderboard, Leaderboard)
    assert isinstance(ge.rewards, RewardCatalog)


def test_gamification_engine_integrated_flow() -> None:
    ge = GamificationSuite()
    # add xp through facade
    ge.progression.add_xp("u1", 300)
    ge.progression.add_coins("u1", 50)
    summary = ge.get_summary("u1")
    assert summary["level"] == 2
    assert summary["total_xp"] == 300
    assert summary["wellness_coins"] == 50
