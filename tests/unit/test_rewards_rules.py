# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reward rule tests
"""Rules of the rewards package: levels, achievements, skill trees, challenges and ranking."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from fluctara.rewards.achievements import (
    ACHIEVEMENTS,
    achievement_catalogue,
    achievements_for_account,
)
from fluctara.rewards.challenges import (
    CHALLENGE_TEMPLATES,
    ChallengeMetric,
    ChallengeType,
    challenge_view,
    is_current,
    is_open,
    new_challenge_record,
)
from fluctara.rewards.leaderboard import (
    DISPLAY_NAME_MAX,
    Participant,
    normalise_display_name,
    ranked_rows,
)
from fluctara.rewards.levels import LEVEL_XP, MAX_LEVEL, level_for_xp, level_thresholds
from fluctara.rewards.skill_trees import SKILL_NODES, SkillTree, tree_for_account, unlock_refusal

NOW = datetime(2026, 9, 15, 12, 0, tzinfo=UTC)


class TestLevels:
    """The level curve and the level an XP total reaches."""

    def test_curve_is_strictly_increasing_from_zero(self) -> None:
        """Level 1 starts at 0 XP and every later level needs more XP than the one before."""
        assert LEVEL_XP[0] == 0
        assert all(later > earlier for earlier, later in zip(LEVEL_XP, LEVEL_XP[1:], strict=False))
        assert MAX_LEVEL == 20

    @pytest.mark.parametrize(
        ("xp", "level"),
        [(-5, 1), (0, 1), (99, 1), (100, 2), (249, 2), (250, 3), (79_999, 19), (80_000, 20)],
    )
    def test_level_for_xp_at_boundaries(self, xp: int, level: int) -> None:
        """A level is reached exactly at its cumulative requirement."""
        assert level_for_xp(xp) == level

    def test_level_for_xp_beyond_the_curve_stays_at_the_top(self) -> None:
        """XP past the last requirement is still the top level."""
        assert level_for_xp(10**9) == MAX_LEVEL

    def test_thresholds_give_the_span_to_the_next_level(self) -> None:
        """Each threshold's span reaches the next requirement; the top level has none."""
        thresholds = level_thresholds()
        assert [t.level for t in thresholds] == list(range(1, MAX_LEVEL + 1))
        assert thresholds[0].xp_required == 0
        assert thresholds[0].xp_to_next == 100
        assert thresholds[1].xp_to_next == 150
        for current, following in zip(thresholds, thresholds[1:], strict=False):
            assert current.xp_required + current.xp_to_next == following.xp_required
        assert thresholds[-1].xp_to_next == 0


class TestAchievements:
    """The achievement catalogue and one account's view of it."""

    def test_catalogue_hides_hidden_entries_unless_asked(self) -> None:
        """Hidden achievements are listed only with ``include_hidden``."""
        visible = {a["id"] for a in achievement_catalogue()}
        everything = {a["id"] for a in achievement_catalogue(include_hidden=True)}
        assert "early_adopter" not in visible
        assert everything == {a.id for a in ACHIEVEMENTS}
        assert everything - visible == {"early_adopter"}

    def test_account_view_flags_earned_and_reveals_earned_hidden(self) -> None:
        """Earned entries are flagged, an earned hidden one appears, unknown ids are ignored."""
        fresh = achievements_for_account([])
        assert not any(a["earned"] for a in fresh)
        assert "early_adopter" not in {a["id"] for a in fresh}
        earned = achievements_for_account(["first_session", "early_adopter", "not_a_catalogue_id"])
        flags = {a["id"]: a["earned"] for a in earned}
        assert flags["first_session"] is True
        assert flags["early_adopter"] is True
        assert flags["session_10"] is False
        assert "not_a_catalogue_id" not in flags

    def test_entries_serialise_to_plain_values(self) -> None:
        """A catalogue entry carries its requirement and plain enum values."""
        first = achievement_catalogue()[0]
        assert first["category"] == "sessions"
        assert first["requirement"] == {"sessions": 1}
        assert set(first) >= {"xp_reward", "coin_reward", "icon", "hidden"}

    def test_no_entry_promises_a_partner_or_an_effect(self) -> None:
        """No achievement text names a partner brand or a percentage effect."""
        text = " ".join(f"{a.name} {a.description}" for a in ACHIEVEMENTS)
        for word in ("Headspace", "Calm App", "Oura", "%"):
            assert word not in text


class TestSkillTrees:
    """Skill-tree views and the unlock rule."""

    def test_tree_view_flags_unlocked_and_available(self) -> None:
        """A node is available once its prerequisites are held."""
        nodes = {n["id"]: n for n in tree_for_account(SkillTree.FOCUS, ["focus_1"])}
        assert set(nodes) == {"focus_1", "focus_2", "focus_3"}
        assert nodes["focus_1"]["unlocked"] is True
        assert nodes["focus_2"]["available"] is True
        assert nodes["focus_2"]["unlocked"] is False
        assert nodes["focus_3"]["available"] is False
        assert nodes["focus_2"]["prerequisites"] == ("focus_1",)

    def test_nodes_make_no_effect_claims(self) -> None:
        """Node descriptions promise no effect on the listener and no feature."""
        for node in SKILL_NODES:
            assert "%" not in node.description
            assert "unlock" not in node.description.lower()

    def test_unknown_node_raises(self) -> None:
        """An identifier outside the catalogue is a KeyError."""
        with pytest.raises(KeyError, match="Unknown skill node"):
            unlock_refusal("nope", 10_000, [])

    def test_refusals_in_order(self) -> None:
        """Held, level, prerequisite and XP refusals each apply; a qualifying unlock has none."""
        assert unlock_refusal("focus_1", 500, ["focus_1"]) == {
            "error": "already_unlocked",
            "node_id": "focus_1",
        }
        assert unlock_refusal("focus_2", 100, ["focus_1"]) == {
            "error": "level_too_low",
            "required": 3,
            "current": 2,
        }
        assert unlock_refusal("focus_2", 250, []) == {
            "error": "prerequisites_missing",
            "missing": ["focus_1"],
        }
        assert unlock_refusal("creativity_1", 150, []) == {
            "error": "insufficient_xp",
            "required": 200,
            "available": 150,
        }
        assert unlock_refusal("focus_2", 250, ["focus_1"]) is None


class TestChallenges:
    """Challenge records, windows and the view one account sees."""

    def _record(self) -> dict[str, object]:
        """Return a seven-day sessions challenge created at ``NOW``."""
        return new_challenge_record(
            "c1",
            name="Five",
            description="Five sessions.",
            challenge_type=ChallengeType.WEEKLY,
            metric=ChallengeMetric.SESSIONS,
            target=5,
            duration_days=7,
            created_by="ops",
            now=NOW,
        )

    def test_new_record_shape(self) -> None:
        """A record opens at creation and closes after its duration."""
        record = self._record()
        assert record["starts_at"] == NOW.isoformat()
        assert record["ends_at"] == (NOW + timedelta(days=7)).isoformat()
        assert record["goal"] == {"metric": "sessions", "target": 5}
        assert record["participants"] == {}
        assert is_current(record)

    def test_retired_shapes_are_not_current(self) -> None:
        """A record without a window or a participant map is not served."""
        assert not is_current({"participants": [], "status": "active"})
        assert not is_current({"ends_at": NOW.isoformat(), "participants": ["a"]})

    def test_window_is_half_open(self) -> None:
        """A challenge is open from its start up to, not including, its end."""
        record = self._record()
        assert is_open(record, NOW)
        assert not is_open(record, NOW - timedelta(seconds=1))
        assert is_open(record, NOW + timedelta(days=7) - timedelta(seconds=1))
        assert not is_open(record, NOW + timedelta(days=7))

    def test_view_hides_other_participants(self) -> None:
        """The view counts participants and shows only the caller's own progress."""
        record = self._record()
        record["participants"] = {
            "alice": {"joined_at": NOW.isoformat(), "progress": 5.0},
            "bob": {"joined_at": NOW.isoformat(), "progress": 2.0},
        }
        alice = challenge_view(record, "alice", NOW)
        assert alice["participant_count"] == 2
        assert alice["joined"] is True
        assert alice["your_progress"] == 5.0
        assert alice["completed"] is True
        assert alice["progress_source"] == "self_reported"
        assert alice["rewards_credited"] is False
        assert "participants" not in alice
        assert "bob" not in repr(alice)
        assert "created_by" not in alice
        bob = challenge_view(record, "bob", NOW)
        assert bob["completed"] is False
        stranger = challenge_view(record, "carol", NOW)
        assert stranger["joined"] is False
        assert stranger["your_progress"] is None
        assert stranger["completed"] is None

    def test_templates_are_valid_create_bodies(self) -> None:
        """Every template names a known type and metric and a positive target and duration."""
        for template in CHALLENGE_TEMPLATES:
            ChallengeType(template["type"])
            ChallengeMetric(template["goal"]["metric"])
            assert template["goal"]["target"] >= 1
            assert template["duration_days"] >= 1


class TestLeaderboardRules:
    """Display-name policy and ranking."""

    def test_name_is_normalised(self) -> None:
        """Whitespace collapses and compatibility characters normalise."""
        assert normalise_display_name("  Calm   River ") == "Calm River"
        assert normalise_display_name("Ｃａｌｍ") == "Calm"

    @pytest.mark.parametrize(
        ("raw", "message"),
        [
            ("x", "2 to 32"),
            ("y" * (DISPLAY_NAME_MAX + 1), "2 to 32"),
            ("   ", "2 to 32"),
            ("ab‮cd", "invisible"),
            ("ab​cd", "invisible"),
            ("ab\x07cd", "invisible"),
            ("me@example.org", "'@'"),
        ],
    )
    def test_name_policy_refusals(self, raw: str, message: str) -> None:
        """Too short, too long, invisible characters and addresses are refused."""
        with pytest.raises(ValueError, match=message):
            normalise_display_name(raw)

    def test_ranking_shares_ranks_and_hides_accounts(self) -> None:
        """Equal XP shares a rank, earlier opt-in lists first, rows carry no account id."""
        rows = ranked_rows(
            [
                Participant("u-low", "Low", 10, "2026-09-01T00:00:00+00:00"),
                Participant("u-late", "Late", 500, "2026-09-03T00:00:00+00:00"),
                Participant("u-early", "Early", 500, "2026-09-02T00:00:00+00:00"),
                Participant("u-top", "Top", 1000, "2026-09-04T00:00:00+00:00"),
            ],
            caller_id="u-late",
        )
        assert [(r["rank"], r["display_name"]) for r in rows] == [
            (1, "Top"),
            (2, "Early"),
            (2, "Late"),
            (4, "Low"),
        ]
        assert [r["is_you"] for r in rows] == [False, False, True, False]
        assert rows[0]["level"] == level_for_xp(1000)
        assert all(set(r) == {"rank", "display_name", "xp", "level", "is_you"} for r in rows)

    def test_empty_ranking(self) -> None:
        """No participants rank to no rows."""
        assert ranked_rows([], "anyone") == []
