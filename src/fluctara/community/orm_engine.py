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

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMCommunityEngine(PersistentEngineMixin):
    """Unified community engine with persistent storage.

    Covers shared protocols, group sessions, challenges, and user profiles.
    """

    _engine_name = "community"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    # --- Shared protocols ---

    def share_protocol(
        self, user_id: str, title: str, description: str = "", config: dict | None = None
    ) -> dict:
        pid = uuid.uuid4().hex[:16]
        data = {
            "protocol_id": pid,
            "author_id": user_id,
            "title": title,
            "description": description,
            "config": config or {},
            "downloads": 0,
            "rating": 0.0,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("shared_protocol", pid, data, user_id=user_id)
        return data

    def list_protocols(self, limit: int = 50) -> list[dict]:
        return self._list_entities("shared_protocol", limit=limit)

    # --- Group sessions ---

    def create_group_session(self, host_id: str, protocol_id: str = "") -> dict:
        sid = uuid.uuid4().hex[:16]
        data = {
            "session_id": sid,
            "host_id": host_id,
            "protocol_id": protocol_id,
            "participants": [host_id],
            "status": "waiting",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("group_session", sid, data, user_id=host_id)
        return data

    def join_group_session(self, session_id: str, user_id: str) -> dict | None:
        s = self._load("group_session", session_id)
        if not s:
            return None
        if user_id not in s["participants"]:
            s["participants"].append(user_id)
        self._store("group_session", session_id, s)
        return s

    # --- Challenges ---

    def create_challenge(self, title: str, description: str = "", target: int = 7) -> dict:
        cid = uuid.uuid4().hex[:16]
        data = {
            "challenge_id": cid,
            "title": title,
            "description": description,
            "target": target,
            "participants": [],
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("challenge", cid, data)
        return data

    def join_challenge(self, challenge_id: str, user_id: str) -> dict | None:
        c = self._load("challenge", challenge_id)
        if not c:
            return None
        if user_id not in c["participants"]:
            c["participants"].append(user_id)
        self._store("challenge", challenge_id, c)
        return c

    # --- Social profiles ---

    def set_profile(self, user_id: str, display_name: str, bio: str = "") -> dict:
        data = {
            "user_id": user_id,
            "display_name": display_name,
            "bio": bio,
        }
        self._store("profile", user_id, data, user_id=user_id)
        return data

    def get_profile(self, user_id: str) -> dict | None:
        return self._load("profile", user_id)

    def follow(self, follower_id: str, target_id: str) -> dict:
        key = f"{follower_id}_{target_id}"
        data = {"follower_id": follower_id, "target_id": target_id}
        self._store("follow", key, data, user_id=follower_id)
        return data

    def get_following(self, user_id: str) -> list[dict]:
        return self._list_entities("follow", user_id=user_id)
