# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Gamification Store
"""ORM-backed gamification store — progress, achievements, challenges, leaderboards."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.gamification.suite import SkillTree, SkillTreeLibrary, UserProgress


class ORMGamificationStore(PersistentEngineMixin):
    """Gamification store with persistent storage."""

    _engine_name = "gamification"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)
        self._skill_trees = SkillTreeLibrary()

    # --- Progression ---

    def _default_progress(self, user_id: str) -> dict[str, Any]:
        """Build a fresh progression record for ``user_id`` (all counters zero)."""
        return {
            "user_id": user_id,
            "xp": 0,
            "level": 1,
            "coins": 0,
            "streak_days": 0,
            "streak_best": 0,
            "achievements": [],
            "skill_nodes_unlocked": [],
            "updated_at": datetime.now(UTC).isoformat(),
        }

    def get_progress(self, user_id: str) -> dict[str, Any]:
        """Return the user's progression, creating a zeroed record on first access.

        The get-or-create runs through :meth:`_store_if_absent` so a read racing
        a concurrent XP award cannot overwrite the awarded record with defaults.
        """
        return self._store_if_absent(
            "progress", user_id, self._default_progress(user_id), user_id=user_id
        )

    def add_xp(self, user_id: str, amount: int) -> dict[str, Any]:
        """Atomically add ``amount`` XP and recompute the derived level.

        Concurrent awards are serialised per user, so no increment is lost; the
        level is recomputed from the post-increment total as ``1 + xp // 1000``.
        """

        def _apply(progress: dict[str, Any]) -> dict[str, Any]:
            progress["xp"] = progress.get("xp", 0) + amount
            progress["level"] = 1 + progress["xp"] // 1000
            progress["updated_at"] = datetime.now(UTC).isoformat()
            return progress

        result = self._mutate(
            "progress",
            user_id,
            _apply,
            user_id=user_id,
            create_default=lambda: self._default_progress(user_id),
        )
        assert result is not None  # create_default guarantees a record
        return result

    def add_coins(self, user_id: str, amount: int) -> dict[str, Any]:
        """Atomically add ``amount`` coins, serialised per user to avoid lost updates."""

        def _apply(progress: dict[str, Any]) -> dict[str, Any]:
            progress["coins"] = progress.get("coins", 0) + amount
            progress["updated_at"] = datetime.now(UTC).isoformat()
            return progress

        result = self._mutate(
            "progress",
            user_id,
            _apply,
            user_id=user_id,
            create_default=lambda: self._default_progress(user_id),
        )
        assert result is not None
        return result

    def update_streak(self, user_id: str) -> dict[str, Any]:
        """Atomically extend the daily streak by one and track the best ever reached."""

        def _apply(progress: dict[str, Any]) -> dict[str, Any]:
            progress["streak_days"] = progress.get("streak_days", 0) + 1
            if progress["streak_days"] > progress.get("streak_best", 0):
                progress["streak_best"] = progress["streak_days"]
            progress["updated_at"] = datetime.now(UTC).isoformat()
            return progress

        result = self._mutate(
            "progress",
            user_id,
            _apply,
            user_id=user_id,
            create_default=lambda: self._default_progress(user_id),
        )
        assert result is not None
        return result

    # --- Achievements ---

    def check_achievements(self, user_id: str, stats: dict[str, Any]) -> list[dict[str, Any]]:
        # Simplified: return empty list (real logic in in-memory engine)
        return []

    def get_user_achievements(self, user_id: str, progress: dict[str, Any]) -> list[dict[str, Any]]:
        return self._list_entities("achievement", user_id=user_id, limit=100)

    def get_all_achievements(self, include_hidden: bool = False) -> list[dict[str, Any]]:
        return self._list_entities("achievement_def", limit=200)

    def award_achievement(self, user_id: str, achievement_id: str, name: str) -> dict[str, Any]:
        aid = uuid.uuid4().hex[:16]
        data = {
            "id": aid,
            "user_id": user_id,
            "achievement_id": achievement_id,
            "name": name,
            "awarded_at": datetime.now(UTC).isoformat(),
        }
        self._store("achievement", aid, data, user_id=user_id)
        return data

    def get_achievements(self, user_id: str) -> list[dict[str, Any]]:
        return self._list_entities("achievement", user_id=user_id, limit=100)

    # --- Skill trees ---

    def get_tree(self, tree: str, unlocked: list[str]) -> list[dict[str, Any]] | None:
        """Return a catalogue tree decorated with the user's unlock state."""
        try:
            skill_tree = SkillTree(tree)
        except ValueError:
            return None
        return self._skill_trees.get_tree(skill_tree, unlocked)

    def unlock_node(self, user_id: str, node_id: str, progress: dict[str, Any]) -> dict[str, Any]:
        """Unlock ``node_id`` on the user's authoritative progression record.

        The caller-supplied ``progress`` only seeds the record if none is stored
        yet; the unlock itself reloads and mutates the live record atomically, so
        a concurrent unlock cannot drop a node. The canonical skill-tree library
        validates the node, level, prerequisites and XP cost before the updated
        progression is persisted.
        """

        outcome: dict[str, Any] = {}

        def _apply(record: dict[str, Any]) -> dict[str, Any]:
            domain_progress = UserProgress(
                user_id=user_id,
                level=int(record.get("level", 1)),
                total_xp=int(record.get("xp", 0)),
                skill_nodes_unlocked=list(record.get("skill_nodes_unlocked", [])),
            )
            outcome.update(self._skill_trees.unlock_node(user_id, node_id, domain_progress))
            if outcome.get("unlocked") is True:
                record["xp"] = domain_progress.total_xp
                record["level"] = domain_progress.level
                record["skill_nodes_unlocked"] = domain_progress.skill_nodes_unlocked
                record["updated_at"] = datetime.now(UTC).isoformat()
            return record

        result = self._mutate(
            "progress",
            user_id,
            _apply,
            user_id=user_id,
            create_default=lambda: progress or self._default_progress(user_id),
        )
        assert result is not None
        return {**outcome, "progress": result}

    # --- Challenges ---

    def create_challenge(self, data: dict[str, Any]) -> dict[str, Any]:
        cid = uuid.uuid4().hex[:16]
        rec = {
            "challenge_id": cid,
            "name": data.get("name", ""),
            "description": data.get("description", ""),
            "type": data.get("type", "weekly"),
            "goal": data.get("goal", {}),
            "xp_reward": data.get("xp_reward", 100),
            "coin_reward": data.get("coin_reward", 20),
            "badge_reward": data.get("badge_reward"),
            "participants": [],
            "status": "active",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("challenge", cid, rec)
        return rec

    def join_challenge(self, challenge_id: str, user_id: str) -> dict[str, Any]:
        """Atomically add ``user_id`` to a challenge's participants (idempotent)."""

        def _apply(c: dict[str, Any]) -> dict[str, Any]:
            participants = c.setdefault("participants", [])
            if user_id not in participants:
                participants.append(user_id)
            return c

        result = self._mutate("challenge", challenge_id, _apply)
        if result is None:
            raise KeyError("Challenge not found")
        return result

    def update_challenge_progress(
        self, challenge_id: str, user_id: str, value: float
    ) -> dict[str, Any]:
        """Atomically add ``value`` to the user's per-challenge progress counter."""

        def _apply(c: dict[str, Any]) -> dict[str, Any]:
            progress = c.setdefault("progress", {})
            progress[user_id] = progress.get(user_id, 0) + value
            return c

        result = self._mutate("challenge", challenge_id, _apply)
        if result is None:
            raise KeyError("Challenge not found")
        return result

    def list_active_challenges(self) -> list[dict[str, Any]]:
        all_c = self._list_entities("challenge", limit=200)
        return [c for c in all_c if c.get("status") == "active"]

    def get_challenge(self, challenge_id: str) -> dict[str, Any]:
        c = self._load("challenge", challenge_id)
        if not c:
            raise KeyError("Challenge not found")
        return c

    # --- Leaderboard ---

    def update_leaderboard(self, user_id: str, score_type: str, value: float) -> dict[str, Any]:
        key = f"{user_id}_{score_type}"
        data = {
            "user_id": user_id,
            "score_type": score_type,
            "value": value,
            "updated_at": datetime.now(UTC).isoformat(),
        }
        self._store("leaderboard", key, data, user_id=user_id)
        return data

    def get_global_leaderboard(self, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        entries = self._list_entities("leaderboard", limit=200)
        entries.sort(key=lambda e: e.get("value", 0), reverse=True)
        return entries[offset : offset + limit]

    def add_friend(self, user_id: str, friend_id: str) -> dict[str, Any]:
        key = f"{user_id}_{friend_id}"
        data = {
            "user_id": user_id,
            "friend_id": friend_id,
            "added_at": datetime.now(UTC).isoformat(),
        }
        self._store("friend", key, data, user_id=user_id)
        return data

    def get_friends_leaderboard(self, user_id: str) -> list[dict[str, Any]]:
        friends = self._list_entities("friend", user_id=user_id, limit=100)
        friend_ids = {f.get("friend_id") for f in friends}
        friend_ids.add(user_id)
        entries = self._list_entities("leaderboard", limit=500)
        return [e for e in entries if e.get("user_id") in friend_ids]

    # --- Rewards ---

    def get_unlockables(self, unlocked: list[str]) -> list[dict[str, Any]]:
        return self._list_entities("unlockable", limit=100)

    def purchase(self, user_id: str, unlock_id: str, user_coins: int) -> dict[str, Any]:
        item = self._load("unlockable", unlock_id)
        if not item:
            raise KeyError("Reward not found")
        return {"purchased": True, "unlock_id": unlock_id}

    def get_partner_rewards(self) -> list[dict[str, Any]]:
        return self._list_entities("partner_reward", limit=100)

    def redeem(self, user_id: str, reward_id: str) -> dict[str, Any]:
        return {
            "redeemed": True,
            "reward_id": reward_id,
            "user_id": user_id,
        }

    # --- Summary ---

    def get_summary(self, user_id: str) -> dict[str, Any]:
        progress = self.get_progress(user_id)
        achievements = self.get_achievements(user_id)
        return {
            "user_id": user_id,
            "progress": progress,
            "achievements_count": len(achievements),
        }
