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
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMCollabEngine(PersistentEngineMixin):
    """Collaboration engine with persistent storage."""

    _engine_name = "collab"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    # --- Channels ---

    def create_channel(
        self,
        name: str,
        channel_type: str = "public",
        creator_id: str = "",
        topic: str = "",
    ) -> dict[str, Any]:
        cid = uuid.uuid4().hex[:16]
        data = {
            "channel_id": cid,
            "name": name,
            "channel_type": channel_type,
            "creator_id": creator_id,
            "topic": topic,
            "members": [creator_id] if creator_id else [],
            "archived": False,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("channel", cid, data)
        return data

    def get_channel(self, channel_id: str) -> dict[str, Any] | None:
        return self._load("channel", channel_id)

    def list_channels(self, user_id: str | None = None) -> list[dict[str, Any]]:
        channels = self._list_entities("channel", limit=200)
        if user_id:
            channels = [c for c in channels if user_id in c.get("members", [])]
        return channels

    def join_channel(self, channel_id: str, user_id: str) -> dict[str, Any] | None:
        ch = self._load("channel", channel_id)
        if not ch:
            return None
        if user_id not in ch["members"]:
            ch["members"].append(user_id)
        self._store("channel", channel_id, ch)
        return ch

    def leave_channel(self, channel_id: str, user_id: str) -> dict[str, Any] | None:
        ch = self._load("channel", channel_id)
        if not ch:
            return None
        if user_id in ch["members"]:
            ch["members"].remove(user_id)
        self._store("channel", channel_id, ch)
        return ch

    def archive_channel(self, channel_id: str) -> dict[str, Any] | None:
        ch = self._load("channel", channel_id)
        if not ch:
            return None
        ch["archived"] = True
        self._store("channel", channel_id, ch)
        return ch

    def set_topic(self, channel_id: str, topic: str) -> dict[str, Any] | None:
        ch = self._load("channel", channel_id)
        if not ch:
            return None
        ch["topic"] = topic
        self._store("channel", channel_id, ch)
        return ch

    # --- Messages ---

    def send_message(
        self,
        channel_id: str,
        sender_id: str,
        content: str,
        thread_id: str | None = None,
    ) -> dict[str, Any] | None:
        ch = self._load("channel", channel_id)
        if not ch:
            return None
        mid = uuid.uuid4().hex[:16]
        data: dict[str, Any] = {
            "message_id": mid,
            "channel_id": channel_id,
            "sender_id": sender_id,
            "content": content,
            "thread_id": thread_id,
            "reactions": {},
            "pinned": False,
            "edited": False,
            "sent_at": datetime.now(UTC).isoformat(),
        }
        self._store("message", mid, data, user_id=sender_id)
        return data

    def edit_message(self, message_id: str, content: str) -> dict[str, Any] | None:
        msg = self._load("message", message_id)
        if not msg:
            return None
        msg["content"] = content
        msg["edited"] = True
        msg["edited_at"] = datetime.now(UTC).isoformat()
        self._store("message", message_id, msg)
        return msg

    def delete_message(self, message_id: str) -> bool:
        return self._delete("message", message_id)

    def get_messages(
        self,
        channel_id: str,
        limit: int = 50,
        thread_id: str | None = None,
    ) -> list[dict[str, Any]]:
        all_msgs = self._list_entities("message", limit=limit * 5)
        msgs = [m for m in all_msgs if m.get("channel_id") == channel_id]
        if thread_id is not None:
            msgs = [m for m in msgs if m.get("thread_id") == thread_id]
        return msgs[:limit]

    def add_reaction(self, message_id: str, user_id: str, emoji: str) -> dict[str, Any] | None:
        msg = self._load("message", message_id)
        if not msg:
            return None
        reactions = msg.setdefault("reactions", {})
        reactions.setdefault(emoji, [])
        if user_id not in reactions[emoji]:
            reactions[emoji].append(user_id)
        self._store("message", message_id, msg)
        return msg

    def remove_reaction(self, message_id: str, user_id: str, emoji: str) -> dict[str, Any] | None:
        msg = self._load("message", message_id)
        if not msg:
            return None
        reactions = msg.get("reactions", {})
        if emoji in reactions and user_id in reactions[emoji]:
            reactions[emoji].remove(user_id)
        self._store("message", message_id, msg)
        return msg

    def pin_message(self, message_id: str) -> dict[str, Any] | None:
        msg = self._load("message", message_id)
        if not msg:
            return None
        msg["pinned"] = True
        self._store("message", message_id, msg)
        return msg

    def unpin_message(self, message_id: str) -> dict[str, Any] | None:
        msg = self._load("message", message_id)
        if not msg:
            return None
        msg["pinned"] = False
        self._store("message", message_id, msg)
        return msg

    def search_messages(
        self,
        query: str,
        channel_id: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        msgs = self._list_entities("message", limit=500)
        if channel_id:
            msgs = [m for m in msgs if m.get("channel_id") == channel_id]
        q = query.lower()
        msgs = [m for m in msgs if q in m.get("content", "").lower()]
        return msgs[:limit]

    # --- Presence (ephemeral, in-memory within engine) ---

    def update_presence(self, user_id: str, status: str) -> dict[str, Any]:
        data = {
            "user_id": user_id,
            "status": status,
            "last_seen": datetime.now(UTC).isoformat(),
        }
        self._store("presence", user_id, data, user_id=user_id)
        return data

    def get_presence(self, user_id: str) -> dict[str, Any] | None:
        return self._load("presence", user_id)

    def list_presence(self) -> list[dict[str, Any]]:
        return self._list_entities("presence", limit=200)

    # --- Typing ---

    def set_typing(self, channel_id: str, user_id: str) -> dict[str, Any]:
        key = f"{channel_id}_{user_id}"
        data = {
            "channel_id": channel_id,
            "user_id": user_id,
            "started_at": datetime.now(UTC).isoformat(),
        }
        self._store("typing", key, data)
        return data

    def clear_typing(self, channel_id: str, user_id: str) -> dict[str, Any]:
        key = f"{channel_id}_{user_id}"
        self._delete("typing", key)
        return {"cleared": True}

    def get_typing(self, channel_id: str) -> dict[str, Any]:
        all_t = self._list_entities("typing", limit=200)
        users = [t for t in all_t if t.get("channel_id") == channel_id]
        return {"channel_id": channel_id, "users": users}

    # --- Notification preferences ---

    def set_notification_pref(
        self,
        user_id: str,
        channel_id: str,
        level: str = "all",
        muted_until: str | None = None,
    ) -> dict[str, Any]:
        key = f"{user_id}_{channel_id}"
        data = {
            "user_id": user_id,
            "channel_id": channel_id,
            "level": level,
            "muted_until": muted_until,
            "updated_at": datetime.now(UTC).isoformat(),
        }
        self._store("notif_pref", key, data, user_id=user_id)
        return data

    def get_notification_pref(self, user_id: str, channel_id: str) -> dict[str, Any]:
        key = f"{user_id}_{channel_id}"
        p = self._load("notif_pref", key)
        return p or {
            "user_id": user_id,
            "channel_id": channel_id,
            "level": "all",
        }

    def list_notification_prefs(self, user_id: str) -> list[dict[str, Any]]:
        return self._list_entities("notif_pref", user_id=user_id, limit=100)
