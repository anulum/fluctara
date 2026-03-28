# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed community engines — protocols, group sessions, challenges, social."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMCommunityEngine(PersistentEngineMixin):
    """Unified community engine with persistent storage."""

    _engine_name = "community"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    # --- Profile ---

    def create_profile(
        self, user_id: str, display_name: str, extras: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        data = {
            "user_id": user_id,
            "display_name": display_name,
            "bio": (extras or {}).get("bio", ""),
            "avatar_url": (extras or {}).get("avatar_url", ""),
            "specialties": (extras or {}).get("specialties", []),
            "badges": [],
            "followers": [],
            "following": [],
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("profile", user_id, data, user_id=user_id)
        return data

    def get_profile(self, user_id: str) -> dict[str, Any] | None:
        return self._load("profile", user_id)

    def update_profile(self, user_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        p = self._load("profile", user_id)
        if not p:
            return None
        p.update(updates)
        self._store("profile", user_id, p, user_id=user_id)
        return p

    def follow_user(self, follower_id: str, target_id: str) -> dict[str, Any]:
        key = f"{follower_id}_{target_id}"
        data = {
            "follower_id": follower_id,
            "target_id": target_id,
            "followed_at": datetime.now(UTC).isoformat(),
        }
        self._store("follow", key, data, user_id=follower_id)
        return {"status": "followed", **data}

    def unfollow_user(self, follower_id: str, target_id: str) -> dict[str, Any]:
        key = f"{follower_id}_{target_id}"
        self._delete("follow", key)
        return {"status": "unfollowed"}

    def award_badge(self, user_id: str, badge: str) -> dict[str, Any] | None:
        p = self._load("profile", user_id)
        if not p:
            return None
        p.setdefault("badges", []).append(badge)
        self._store("profile", user_id, p, user_id=user_id)
        return p

    def get_experts(self) -> list[dict[str, Any]]:
        profiles = self._list_entities("profile", limit=100)
        return [p for p in profiles if p.get("specialties")]

    # --- Marketplace ---

    def share_protocol(
        self, creator_id: str, creator_name: str, data: dict[str, Any]
    ) -> dict[str, Any]:
        pid = uuid.uuid4().hex[:16]
        rec = {
            "protocol_id": pid,
            "creator_id": creator_id,
            "creator_name": creator_name,
            "name": data.get("name", ""),
            "description": data.get("description", ""),
            "goal": data.get("goal", ""),
            "parameters": data.get("parameters", {}),
            "visibility": data.get("visibility", "public"),
            "tags": data.get("tags", []),
            "downloads": 0,
            "likes": 0,
            "rating": 0.0,
            "rating_count": 0,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("shared_protocol", pid, rec, user_id=creator_id)
        return rec

    def browse_protocols(
        self,
        goal: str | None = None,
        tags: list[str] | None = None,
        sort_by: str = "downloads",
        limit: int = 20,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        all_p = self._list_entities("shared_protocol", limit=200)
        if goal:
            all_p = [p for p in all_p if p.get("goal") == goal]
        if tags:
            all_p = [p for p in all_p if set(tags) & set(p.get("tags", []))]
        return all_p[offset : offset + limit]

    def get_shared_protocol(self, protocol_id: str) -> dict[str, Any] | None:
        return self._load("shared_protocol", protocol_id)

    def download_protocol(self, protocol_id: str, user_id: str) -> dict[str, Any] | None:
        p = self._load("shared_protocol", protocol_id)
        if not p:
            return None
        p["downloads"] = p.get("downloads", 0) + 1
        self._store("shared_protocol", protocol_id, p)
        return p

    def like_protocol(self, protocol_id: str) -> dict[str, Any] | None:
        p = self._load("shared_protocol", protocol_id)
        if not p:
            return None
        p["likes"] = p.get("likes", 0) + 1
        self._store("shared_protocol", protocol_id, p)
        return p

    def rate_protocol(self, protocol_id: str, rating: float) -> dict[str, Any] | None:
        p = self._load("shared_protocol", protocol_id)
        if not p:
            return None
        cnt = p.get("rating_count", 0)
        avg = p.get("rating", 0.0)
        new_cnt = cnt + 1
        p["rating"] = (avg * cnt + rating) / new_cnt
        p["rating_count"] = new_cnt
        self._store("shared_protocol", protocol_id, p)
        return p

    def get_user_library(self, user_id: str) -> list[dict[str, Any]]:
        return self._list_entities("shared_protocol", user_id=user_id, limit=100)

    # --- Group sessions ---

    def create_group_session(
        self, host_id: str, host_name: str, data: dict[str, Any]
    ) -> dict[str, Any]:
        sid = uuid.uuid4().hex[:16]
        rec = {
            "session_id": sid,
            "host_id": host_id,
            "host_name": host_name,
            "title": data.get("title", ""),
            "description": data.get("description", ""),
            "mode": data.get("mode", "guided"),
            "protocol": data.get("protocol", {}),
            "max_participants": data.get("max_participants", 10),
            "scheduled_time": data.get("scheduled_time", ""),
            "participants": [host_id],
            "messages": [],
            "status": "waiting",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("group_session", sid, rec, user_id=host_id)
        return rec

    def join_group_session(self, session_id: str, user_id: str) -> dict[str, Any] | None:
        s = self._load("group_session", session_id)
        if not s or s.get("status") not in ("waiting", "scheduled"):
            return None
        if user_id not in s["participants"]:
            s["participants"].append(user_id)
        self._store("group_session", session_id, s)
        return s

    def leave_group_session(self, session_id: str, user_id: str) -> dict[str, Any] | None:
        s = self._load("group_session", session_id)
        if not s:
            return None
        if user_id in s["participants"]:
            s["participants"].remove(user_id)
        self._store("group_session", session_id, s)
        return s

    def start_group_session(self, session_id: str, host_id: str) -> dict[str, Any] | None:
        s = self._load("group_session", session_id)
        if not s or s.get("host_id") != host_id:
            return None
        s["status"] = "active"
        self._store("group_session", session_id, s)
        return s

    def end_group_session(self, session_id: str, host_id: str) -> dict[str, Any] | None:
        s = self._load("group_session", session_id)
        if not s or s.get("host_id") != host_id:
            return None
        s["status"] = "ended"
        s["ended_at"] = datetime.now(UTC).isoformat()
        self._store("group_session", session_id, s)
        return s

    def send_message(
        self, session_id: str, user_id: str, user_name: str, content: str
    ) -> dict[str, Any] | None:
        s = self._load("group_session", session_id)
        if not s:
            return None
        msg = {
            "message_id": uuid.uuid4().hex[:16],
            "user_id": user_id,
            "user_name": user_name,
            "content": content,
            "sent_at": datetime.now(UTC).isoformat(),
        }
        s.setdefault("messages", []).append(msg)
        self._store("group_session", session_id, s)
        return msg

    def get_messages(self, session_id: str, limit: int = 50) -> list[dict[str, Any]]:
        s = self._load("group_session", session_id)
        if not s:
            return []
        return s.get("messages", [])[-limit:]  # type: ignore[no-any-return]

    def list_active_sessions(self) -> list[dict[str, Any]]:
        all_s = self._list_entities("group_session", limit=200)
        return [s for s in all_s if s.get("status") == "active"]

    def list_scheduled_sessions(self) -> list[dict[str, Any]]:
        all_s = self._list_entities("group_session", limit=200)
        return [s for s in all_s if s.get("status") in ("waiting", "scheduled")]

    # --- Challenges ---

    def create_challenge(self, creator_id: str, data: dict[str, Any]) -> dict[str, Any]:
        cid = uuid.uuid4().hex[:16]
        rec = {
            "challenge_id": cid,
            "creator_id": creator_id,
            "title": data.get("title", ""),
            "description": data.get("description", ""),
            "challenge_type": data.get("challenge_type", "streak"),
            "goal_value": data.get("goal_value", 7.0),
            "start_date": data.get("start_date", ""),
            "end_date": data.get("end_date", ""),
            "rewards": data.get("rewards", []),
            "participants": [],
            "status": "active",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("challenge", cid, rec, user_id=creator_id)
        return rec

    def join_challenge(self, challenge_id: str, user_id: str) -> dict[str, Any] | None:
        c = self._load("challenge", challenge_id)
        if not c:
            return None
        if user_id not in c["participants"]:
            c["participants"].append(user_id)
        self._store("challenge", challenge_id, c)
        return c

    def update_progress(
        self, challenge_id: str, user_id: str, value: float
    ) -> dict[str, Any] | None:
        c = self._load("challenge", challenge_id)
        if not c:
            return None
        progress = c.setdefault("progress", {})
        progress[user_id] = progress.get(user_id, 0) + value
        self._store("challenge", challenge_id, c)
        return c

    def get_active_challenges(self) -> list[dict[str, Any]]:
        all_c = self._list_entities("challenge", limit=200)
        return [c for c in all_c if c.get("status") == "active"]

    def get_user_challenges(self, user_id: str) -> list[dict[str, Any]]:
        all_c = self._list_entities("challenge", limit=200)
        return [c for c in all_c if user_id in c.get("participants", [])]
