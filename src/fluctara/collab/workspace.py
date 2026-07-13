# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Collab Workspace
"""Collaboration workspace: channels, messages, presence, typing, notifications, search."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class ChannelType(StrEnum):
    PUBLIC = "public"
    PRIVATE = "private"
    DIRECT = "direct"
    ANNOUNCEMENT = "announcement"


class PresenceStatus(StrEnum):
    ONLINE = "online"
    AWAY = "away"
    DND = "dnd"
    OFFLINE = "offline"


class NotifyLevel(StrEnum):
    ALL = "all"
    MENTIONS = "mentions"
    NONE = "none"


@dataclass
class Channel:
    channel_id: str
    name: str
    channel_type: str
    created_by: str
    topic: str = ""
    members: list[str] = field(default_factory=list)
    pinned_messages: list[str] = field(default_factory=list)
    created_at: str = ""
    archived: bool = False


@dataclass
class Message:
    message_id: str
    channel_id: str
    sender_id: str
    content: str
    created_at: str
    edited_at: str | None = None
    thread_id: str | None = None
    reactions: dict[str, list[str]] = field(default_factory=dict)
    pinned: bool = False


@dataclass
class UserPresence:
    user_id: str
    status: str
    last_seen: str
    typing_in: str | None = None


@dataclass
class NotificationPref:
    user_id: str
    channel_id: str
    level: str = "all"
    muted_until: str | None = None


class CollabWorkspace:
    """In-memory collaboration workspace: channels, messages, presence, typing, prefs."""

    def __init__(self) -> None:
        self._channels: dict[str, Channel] = {}
        self._messages: dict[str, Message] = {}
        self._presence: dict[str, UserPresence] = {}
        self._prefs: dict[str, NotificationPref] = {}
        self._typing: dict[str, set[str]] = {}

    # --- Channels ---

    def create_channel(
        self,
        name: str,
        channel_type: str,
        created_by: str,
        topic: str = "",
    ) -> Channel:
        cid = uuid.uuid4().hex[:12]
        ch = Channel(
            channel_id=cid,
            name=name,
            channel_type=channel_type,
            created_by=created_by,
            topic=topic,
            members=[created_by],
            created_at=datetime.now(UTC).isoformat(),
        )
        self._channels[cid] = ch
        self._typing[cid] = set()
        return ch

    def get_channel(self, channel_id: str) -> dict[str, Any] | None:
        ch = self._channels.get(channel_id)
        return asdict(ch) if ch else None

    def list_channels(self, user_id: str | None = None) -> list[dict[str, Any]]:
        items = list(self._channels.values())
        if user_id:
            items = [
                c
                for c in items
                if user_id in c.members or c.channel_type == ChannelType.PUBLIC.value
            ]
        return [asdict(c) for c in items if not c.archived]

    def join_channel(self, channel_id: str, user_id: str) -> dict[str, Any] | None:
        ch = self._channels.get(channel_id)
        if not ch:
            return None
        if user_id not in ch.members:
            ch.members.append(user_id)
        return asdict(ch)

    def leave_channel(self, channel_id: str, user_id: str) -> dict[str, Any] | None:
        ch = self._channels.get(channel_id)
        if not ch:
            return None
        if user_id in ch.members:
            ch.members.remove(user_id)
        return asdict(ch)

    def archive_channel(self, channel_id: str) -> dict[str, Any] | None:
        ch = self._channels.get(channel_id)
        if not ch:
            return None
        ch.archived = True
        return asdict(ch)

    def set_topic(self, channel_id: str, topic: str) -> dict[str, Any] | None:
        ch = self._channels.get(channel_id)
        if not ch:
            return None
        ch.topic = topic
        return asdict(ch)

    # --- Messages ---

    def send_message(
        self,
        channel_id: str,
        sender_id: str,
        content: str,
        thread_id: str | None = None,
    ) -> Message | None:
        if channel_id not in self._channels:
            return None
        mid = uuid.uuid4().hex[:16]
        msg = Message(
            message_id=mid,
            channel_id=channel_id,
            sender_id=sender_id,
            content=content,
            created_at=datetime.now(UTC).isoformat(),
            thread_id=thread_id,
        )
        self._messages[mid] = msg
        return msg

    def edit_message(self, message_id: str, content: str) -> dict[str, Any] | None:
        msg = self._messages.get(message_id)
        if not msg:
            return None
        msg.content = content
        msg.edited_at = datetime.now(UTC).isoformat()
        return asdict(msg)

    def delete_message(self, message_id: str) -> bool:
        return self._messages.pop(message_id, None) is not None

    def get_messages(
        self, channel_id: str, limit: int = 50, thread_id: str | None = None
    ) -> list[dict[str, Any]]:
        msgs = [
            m
            for m in self._messages.values()
            if m.channel_id == channel_id and m.thread_id == thread_id
        ]
        msgs.sort(key=lambda m: m.created_at, reverse=True)
        return [asdict(m) for m in msgs[:limit]]

    def add_reaction(self, message_id: str, user_id: str, emoji: str) -> dict[str, Any] | None:
        msg = self._messages.get(message_id)
        if not msg:
            return None
        msg.reactions.setdefault(emoji, [])
        if user_id not in msg.reactions[emoji]:
            msg.reactions[emoji].append(user_id)
        return asdict(msg)

    def remove_reaction(self, message_id: str, user_id: str, emoji: str) -> dict[str, Any] | None:
        msg = self._messages.get(message_id)
        if not msg:
            return None
        users = msg.reactions.get(emoji, [])
        if user_id in users:
            users.remove(user_id)
            if not users:
                del msg.reactions[emoji]
        return asdict(msg)

    def pin_message(self, message_id: str) -> dict[str, Any] | None:
        msg = self._messages.get(message_id)
        if not msg:
            return None
        msg.pinned = True
        ch = self._channels.get(msg.channel_id)
        if ch and message_id not in ch.pinned_messages:
            ch.pinned_messages.append(message_id)
        return asdict(msg)

    def unpin_message(self, message_id: str) -> dict[str, Any] | None:
        msg = self._messages.get(message_id)
        if not msg:
            return None
        msg.pinned = False
        ch = self._channels.get(msg.channel_id)
        if ch and message_id in ch.pinned_messages:
            ch.pinned_messages.remove(message_id)
        return asdict(msg)

    def search_messages(
        self, query: str, channel_id: str | None = None, limit: int = 20
    ) -> list[dict[str, Any]]:
        q = query.lower()
        results = []
        for m in self._messages.values():
            if channel_id and m.channel_id != channel_id:
                continue
            if q in m.content.lower():
                results.append(asdict(m))
            if len(results) >= limit:
                break
        return results

    # --- Presence ---

    def update_presence(self, user_id: str, status: str) -> UserPresence:
        p = self._presence.get(user_id)
        if p:
            p.status = status
            p.last_seen = datetime.now(UTC).isoformat()
        else:
            p = UserPresence(
                user_id=user_id,
                status=status,
                last_seen=datetime.now(UTC).isoformat(),
            )
            self._presence[user_id] = p
        return p

    def get_presence(self, user_id: str) -> dict[str, Any] | None:
        p = self._presence.get(user_id)
        return asdict(p) if p else None

    def list_presence(self, user_ids: list[str] | None = None) -> list[dict[str, Any]]:
        items = list(self._presence.values())
        if user_ids:
            items = [p for p in items if p.user_id in user_ids]
        return [asdict(p) for p in items]

    # --- Typing ---

    def set_typing(self, channel_id: str, user_id: str) -> dict[str, Any]:
        self._typing.setdefault(channel_id, set()).add(user_id)
        p = self._presence.get(user_id)
        if p:
            p.typing_in = channel_id
        return {"channel_id": channel_id, "typing": list(self._typing[channel_id])}

    def clear_typing(self, channel_id: str, user_id: str) -> dict[str, Any]:
        s = self._typing.get(channel_id, set())
        s.discard(user_id)
        p = self._presence.get(user_id)
        if p and p.typing_in == channel_id:
            p.typing_in = None
        return {"channel_id": channel_id, "typing": list(s)}

    def get_typing(self, channel_id: str) -> dict[str, Any]:
        return {"channel_id": channel_id, "typing": list(self._typing.get(channel_id, set()))}

    # --- Notification preferences ---

    def set_notification_pref(
        self,
        user_id: str,
        channel_id: str,
        level: str = "all",
        muted_until: str | None = None,
    ) -> NotificationPref:
        key = f"{user_id}:{channel_id}"
        pref = NotificationPref(
            user_id=user_id,
            channel_id=channel_id,
            level=level,
            muted_until=muted_until,
        )
        self._prefs[key] = pref
        return pref

    def get_notification_pref(self, user_id: str, channel_id: str) -> dict[str, Any]:
        key = f"{user_id}:{channel_id}"
        pref = self._prefs.get(key)
        if pref:
            return asdict(pref)
        return asdict(NotificationPref(user_id=user_id, channel_id=channel_id))

    def list_notification_prefs(self, user_id: str) -> list[dict[str, Any]]:
        return [asdict(p) for p in self._prefs.values() if p.user_id == user_id]
