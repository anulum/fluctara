# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed collaboration engine — channels, messages, presence."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMCollabEngine(PersistentEngineMixin):
    """Collaboration engine with persistent storage.

    Stores channels, messages, and notification preferences.
    Presence state stays in-memory (ephemeral by nature).
    """

    _engine_name = "collab"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_channel(self, name: str, channel_type: str = "public", creator_id: str = "") -> dict:
        cid = uuid.uuid4().hex[:16]
        data = {
            "channel_id": cid,
            "name": name,
            "channel_type": channel_type,
            "creator_id": creator_id,
            "members": [creator_id] if creator_id else [],
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("channel", cid, data)
        return data

    def get_channel(self, channel_id: str) -> dict | None:
        return self._load("channel", channel_id)

    def list_channels(self, limit: int = 50) -> list[dict]:
        return self._list_entities("channel", limit=limit)

    def send_message(self, channel_id: str, sender_id: str, content: str) -> dict:
        mid = uuid.uuid4().hex[:16]
        data = {
            "message_id": mid,
            "channel_id": channel_id,
            "sender_id": sender_id,
            "content": content,
            "sent_at": datetime.now(UTC).isoformat(),
        }
        self._store("message", mid, data, user_id=sender_id)
        return data

    def get_messages(self, channel_id: str, limit: int = 50) -> list[dict]:
        all_msgs = self._list_entities("message", limit=limit * 5)
        return [m for m in all_msgs if m.get("channel_id") == channel_id][:limit]

    def join_channel(self, channel_id: str, user_id: str) -> dict | None:
        ch = self._load("channel", channel_id)
        if not ch:
            return None
        if user_id not in ch["members"]:
            ch["members"].append(user_id)
        self._store("channel", channel_id, ch)
        return ch
