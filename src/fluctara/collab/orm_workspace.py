# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Collab Workspace
"""ORM-backed collaboration workspace — channels, messages, presence."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin

# Channel types whose contents are visible to any authenticated user — a public
# directory, like a workspace's open channels. Private and direct channels are
# confidential to their member set. Mirrors the /api/v3/collab-msg compat surface
# so both collaboration surfaces enforce the same workspace-directory model.
_OPEN_CHANNEL_TYPES = frozenset({"public", "announcement"})

#: A direct channel holds at most this many people (members and pending invitations together).
DIRECT_CHANNEL_SIZE = 2


class CollabForbidden(PermissionError):
    """The caller may see a channel/message but is not permitted the action.

    Raised for a mutation whose role the caller lacks — editing or deleting
    another member's message, archiving a channel one did not create, or setting
    a topic / pinning / posting in a channel one has not joined. The route
    translates it to HTTP 403. A resource the caller may not even *see* is never
    surfaced this way: it folds into the same empty / ``None`` result an unknown
    id returns (HTTP 404), so a private channel's existence is not leaked to a
    non-member who merely guesses its id.
    """


class CollabRefused(ValueError):
    """The action does not apply to this channel or member (HTTP 400).

    Raised for an invitation to an open channel, to someone already a member or already invited,
    or past a direct channel's two people; and for removing a member from an open or a direct
    channel, or the creator from their own channel.
    """


class ORMCollabWorkspace(PersistentEngineMixin):
    """Collaboration workspace with persistent storage.

    Every caller-facing method takes an opt-in ``caller_id``. ``None`` marks a
    trusted in-process caller (the engine's own unit tests) and skips all
    authorisation, preserving the original single-argument semantics; the REST
    routes always pass the authenticated user, so real traffic is scoped for
    real. Visibility follows the channel type: public / announcement channels are
    an open directory; private / direct channels are confidential to their
    members, and a mutation is reserved for the message author, the channel
    creator or a member as the action requires.
    """

    _engine_name = "collab"

    def __init__(self, db: Session | None = None):
        """Bind the store to ``db``, or keep records in memory without one."""
        self._init_persistent(db)

    # --- Authorisation helpers ---

    @staticmethod
    def _can_see(ch: dict[str, Any] | None, caller_id: str | None) -> bool:
        """Whether ``caller_id`` may read ``ch`` (its contents, members, topic)."""
        if ch is None:
            return False
        if caller_id is None:
            return True
        if ch.get("channel_type") in _OPEN_CHANNEL_TYPES:
            return True
        return caller_id in ch.get("members", [])

    @staticmethod
    def _is_member(ch: dict[str, Any], caller_id: str | None) -> bool:
        """Whether ``caller_id`` has joined ``ch`` (``None`` = trusted caller)."""
        return caller_id is None or caller_id in ch.get("members", [])

    def _visible_channel(self, channel_id: str, caller_id: str | None) -> dict[str, Any] | None:
        """Load a channel only if ``caller_id`` may see it, else ``None``."""
        ch = self._load("channel", channel_id)
        return ch if self._can_see(ch, caller_id) else None

    def _msg_visible(self, msg: dict[str, Any], caller_id: str | None) -> bool:
        """Whether ``caller_id`` may see the message's channel (``None`` = trusted)."""
        if caller_id is None:
            return True
        return self._visible_channel(msg.get("channel_id", ""), caller_id) is not None

    def _shares_channel(self, target: str, caller: str) -> bool:
        """Whether ``caller`` and ``target`` are members of a common channel, among all channels."""
        if target == caller:
            return True
        for c in self._list_entities("channel", limit=None):
            members = c.get("members", [])
            if caller in members and target in members:
                return True
        return False

    # --- Channels ---

    def create_channel(
        self,
        name: str,
        channel_type: str = "public",
        creator_id: str = "",
        topic: str = "",
    ) -> dict[str, Any]:
        """Create a channel of ``channel_type`` with its creator as the only member."""
        cid = uuid.uuid4().hex[:16]
        data = {
            "channel_id": cid,
            "name": name,
            "channel_type": channel_type,
            "creator_id": creator_id,
            "topic": topic,
            "members": [creator_id] if creator_id else [],
            "invited": {},
            "archived": False,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("channel", cid, data)
        return data

    def get_channel(self, channel_id: str, caller_id: str | None = None) -> dict[str, Any] | None:
        """Return a channel; ``None`` when absent or not visible to ``caller_id``."""
        return self._visible_channel(channel_id, caller_id)

    def list_channels(self, user_id: str | None = None) -> list[dict[str, Any]]:
        """Return every channel ``user_id`` belongs to (or every one), newest with a database."""
        channels = self._list_entities("channel", limit=None)
        if user_id:
            channels = [c for c in channels if user_id in c.get("members", [])]
        return channels

    def join_channel(self, channel_id: str, user_id: str) -> dict[str, Any] | None:
        """Add ``user_id`` to the channel; ``None`` when absent or closed to them.

        Anyone may join a public or announcement channel. A private or direct channel admits
        only a member (no change) or someone with a pending invitation, which joining consumes;
        to anyone else it is ``None``, as if it did not exist (owner decision 2026-11-23).
        """
        ch = self._load("channel", channel_id)
        if not ch:
            return None
        invited: dict[str, str] = ch.setdefault("invited", {})
        if ch.get("channel_type") not in _OPEN_CHANNEL_TYPES and user_id not in ch["members"]:
            if user_id not in invited:
                return None
            del invited[user_id]
        if user_id not in ch["members"]:
            ch["members"].append(user_id)
        self._store("channel", channel_id, ch)
        return ch

    def invite_member(
        self, channel_id: str, invitee_id: str, caller_id: str
    ) -> dict[str, Any] | None:
        """Invite ``invitee_id`` into a private or direct channel; ``None`` if absent or hidden.

        Only a member may invite (``CollabForbidden``). ``CollabRefused`` for an open channel,
        an invitee who is already a member or already invited, or a direct channel that would
        exceed :data:`DIRECT_CHANNEL_SIZE` people. The invitation records who sent it.
        """
        ch = self._visible_channel(channel_id, caller_id)
        if ch is None:
            return None
        if caller_id not in ch["members"]:
            raise CollabForbidden("Only a channel member can invite")
        if ch.get("channel_type") in _OPEN_CHANNEL_TYPES:
            raise CollabRefused("Anyone can join an open channel; it takes no invitation")
        invited: dict[str, str] = ch.setdefault("invited", {})
        if invitee_id in ch["members"] or invitee_id in invited:
            raise CollabRefused("That user is already a member or already invited")
        if (
            ch.get("channel_type") == "direct"
            and len(ch["members"]) + len(invited) >= DIRECT_CHANNEL_SIZE
        ):
            raise CollabRefused("A direct channel holds two people")
        invited[invitee_id] = caller_id
        self._store("channel", channel_id, ch)
        return ch

    def revoke_invitation(
        self, channel_id: str, invitee_id: str, caller_id: str
    ) -> dict[str, Any] | None:
        """Withdraw a pending invitation; ``None`` if the channel or the invitation is not there.

        Only the member who sent it or the channel creator may revoke it (``CollabForbidden``).
        """
        ch = self._visible_channel(channel_id, caller_id)
        if ch is None:
            return None
        invited: dict[str, str] = ch.setdefault("invited", {})
        if invitee_id not in invited:
            return None
        if caller_id not in (invited[invitee_id], ch.get("creator_id")):
            raise CollabForbidden("Only the inviter or the channel creator can revoke it")
        del invited[invitee_id]
        self._store("channel", channel_id, ch)
        return ch

    def remove_member(
        self, channel_id: str, member_id: str, caller_id: str
    ) -> dict[str, Any] | None:
        """Remove another member from a private channel; ``None`` if absent, hidden or not a member.

        Only the creator may remove (``CollabForbidden``). ``CollabRefused`` for an open channel
        (anyone may rejoin it), a direct channel (its people are fixed) or the creator themself
        (who leaves instead). The removed member needs a new invitation to come back.
        """
        ch = self._visible_channel(channel_id, caller_id)
        if ch is None:
            return None
        if ch.get("creator_id") != caller_id:
            raise CollabForbidden("Only the channel creator can remove a member")
        if ch.get("channel_type") != "private":
            raise CollabRefused("Only a private channel's members can be removed")
        if member_id == caller_id:
            raise CollabRefused("The creator leaves the channel instead")
        if member_id not in ch["members"]:
            return None
        ch["members"].remove(member_id)
        self._store("channel", channel_id, ch)
        return ch

    def list_invitations(self, user_id: str) -> list[dict[str, Any]]:
        """Return the channels inviting ``user_id``: id, name, type and inviter, newest first.

        Every channel is considered (no cap). An invitee is not a member, so this is how they
        learn a private channel's id and name before joining.
        """
        return [
            {
                "channel_id": c["channel_id"],
                "name": c.get("name", ""),
                "channel_type": c.get("channel_type", ""),
                "invited_by": c["invited"][user_id],
            }
            for c in self._list_entities("channel", limit=None)
            if user_id in c.get("invited", {})
        ]

    def leave_channel(self, channel_id: str, user_id: str) -> dict[str, Any] | None:
        """Remove ``user_id`` from the channel; ``None`` when absent or not visible to them.

        A private or direct channel the user is not in is ``None`` as if it did not exist, so
        leaving cannot be used to read its roster or invitations.
        """
        ch = self._visible_channel(channel_id, user_id)
        if not ch:
            return None
        if user_id in ch["members"]:
            ch["members"].remove(user_id)
        self._store("channel", channel_id, ch)
        return ch

    def archive_channel(
        self, channel_id: str, caller_id: str | None = None
    ) -> dict[str, Any] | None:
        """Archive the channel; creator only (``CollabForbidden``); ``None`` if absent or hidden."""
        ch = self._visible_channel(channel_id, caller_id)
        if ch is None:
            return None
        if caller_id is not None and ch.get("creator_id") != caller_id:
            raise CollabForbidden("Only the channel creator can archive it")
        ch["archived"] = True
        self._store("channel", channel_id, ch)
        return ch

    def set_topic(
        self, channel_id: str, topic: str, caller_id: str | None = None
    ) -> dict[str, Any] | None:
        """Set the topic; members only (``CollabForbidden``); ``None`` if absent or hidden."""
        ch = self._visible_channel(channel_id, caller_id)
        if ch is None:
            return None
        if not self._is_member(ch, caller_id):
            raise CollabForbidden("Only a channel member can set the topic")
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
        caller_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Post a message (in a thread if given); members only; ``None`` if absent or hidden."""
        ch = self._visible_channel(channel_id, caller_id)
        if ch is None:
            return None
        if not self._is_member(ch, caller_id):
            raise CollabForbidden("Join the channel before posting")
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

    def edit_message(
        self, message_id: str, content: str, caller_id: str | None = None
    ) -> dict[str, Any] | None:
        """Replace a message's content; its author only (``CollabForbidden``); else ``None``."""
        msg = self._load("message", message_id)
        if msg is None:
            return None
        if not self._msg_visible(msg, caller_id):
            return None
        if caller_id is not None and msg.get("sender_id") != caller_id:
            raise CollabForbidden("Only the message author can edit it")
        msg["content"] = content
        msg["edited"] = True
        msg["edited_at"] = datetime.now(UTC).isoformat()
        self._store("message", message_id, msg)
        return msg

    def delete_message(self, message_id: str, caller_id: str | None = None) -> bool:
        """Delete a message; its author only (``CollabForbidden``); ``False`` when not found."""
        if caller_id is not None:
            msg = self._load("message", message_id)
            if msg is None:
                return False
            if not self._msg_visible(msg, caller_id):
                return False
            if msg.get("sender_id") != caller_id:
                raise CollabForbidden("Only the message author can delete it")
        return self._delete("message", message_id)

    def get_messages(
        self,
        channel_id: str,
        limit: int = 50,
        thread_id: str | None = None,
        caller_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return the newest ``limit`` messages of the channel (of a thread if given), newest first.

        Every stored message is considered before the channel filter, so a quiet channel in a busy
        workspace returns all it holds up to ``limit``; empty when the channel is not visible.
        """
        if caller_id is not None and self._visible_channel(channel_id, caller_id) is None:
            return []
        msgs = [m for m in self._all_messages_newest_first() if m.get("channel_id") == channel_id]
        if thread_id is not None:
            msgs = [m for m in msgs if m.get("thread_id") == thread_id]
        return msgs[:limit]

    def _all_messages_newest_first(self) -> list[dict[str, Any]]:
        """Return every stored message, newest ``sent_at`` first (ties by id), uncapped."""
        msgs = self._list_entities("message", limit=None)
        msgs.sort(key=lambda m: (str(m.get("sent_at", "")), str(m.get("message_id", ""))))
        msgs.reverse()
        return msgs

    def add_reaction(
        self,
        message_id: str,
        user_id: str,
        emoji: str,
        caller_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Add ``user_id``'s ``emoji`` reaction once; ``None`` when absent or not visible."""
        msg = self._load("message", message_id)
        if msg is None:
            return None
        if not self._msg_visible(msg, caller_id):
            return None
        reactions = msg.setdefault("reactions", {})
        reactions.setdefault(emoji, [])
        if user_id not in reactions[emoji]:
            reactions[emoji].append(user_id)
        self._store("message", message_id, msg)
        return msg

    def remove_reaction(
        self,
        message_id: str,
        user_id: str,
        emoji: str,
        caller_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Remove ``user_id``'s ``emoji`` reaction; ``None`` when absent or not visible."""
        msg = self._load("message", message_id)
        if msg is None:
            return None
        if not self._msg_visible(msg, caller_id):
            return None
        reactions = msg.get("reactions", {})
        if emoji in reactions and user_id in reactions[emoji]:
            reactions[emoji].remove(user_id)
        self._store("message", message_id, msg)
        return msg

    def _set_pinned(
        self, message_id: str, pinned: bool, caller_id: str | None
    ) -> dict[str, Any] | None:
        msg = self._load("message", message_id)
        if msg is None:
            return None
        if caller_id is not None:
            ch = self._visible_channel(msg.get("channel_id", ""), caller_id)
            if ch is None:
                return None
            if not self._is_member(ch, caller_id):
                raise CollabForbidden("Only a channel member can pin messages")
        msg["pinned"] = pinned
        self._store("message", message_id, msg)
        return msg

    def pin_message(self, message_id: str, caller_id: str | None = None) -> dict[str, Any] | None:
        """Pin a message; members only (``CollabForbidden``); else ``None``."""
        return self._set_pinned(message_id, True, caller_id)

    def unpin_message(self, message_id: str, caller_id: str | None = None) -> dict[str, Any] | None:
        """Unpin a message; members only (``CollabForbidden``); else ``None``."""
        return self._set_pinned(message_id, False, caller_id)

    def search_messages(
        self,
        query: str,
        channel_id: str | None = None,
        limit: int = 20,
        caller_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return the newest ``limit`` messages containing ``query`` (any case) the caller may see.

        Every stored message is considered, newest first; each match's channel is checked for the
        caller, so a visible channel is never missed because many others exist.
        """
        msgs = self._all_messages_newest_first()
        if channel_id:
            msgs = [m for m in msgs if m.get("channel_id") == channel_id]
        q = query.lower()
        msgs = [m for m in msgs if q in m.get("content", "").lower()]
        if caller_id is not None:
            seen: dict[str, bool] = {}
            visible = []
            for m in msgs:
                cid = str(m.get("channel_id", ""))
                if cid not in seen:
                    seen[cid] = self._visible_channel(cid, caller_id) is not None
                if seen[cid]:
                    visible.append(m)
            msgs = visible
        return msgs[:limit]

    # --- Presence (ephemeral, in-memory within engine) ---

    def update_presence(self, user_id: str, status: str) -> dict[str, Any]:
        """Record the user's status as given, stamped now."""
        data = {
            "user_id": user_id,
            "status": status,
            "last_seen": datetime.now(UTC).isoformat(),
        }
        self._store("presence", user_id, data, user_id=user_id)
        return data

    def get_presence(self, user_id: str, caller_id: str | None = None) -> dict[str, Any] | None:
        """Return a user's presence when the caller shares a channel with them, else ``None``."""
        if caller_id is not None and not self._shares_channel(user_id, caller_id):
            return None
        return self._load("presence", user_id)

    def list_presence(self, caller_id: str | None = None) -> list[dict[str, Any]]:
        """Return the presence of the caller and everyone sharing a channel with them.

        Every channel and every presence is read (the newest first with a database), so a
        peer whose shared channel or presence is older than the newest 200 is still seen
        (since 2026-11-24; before, 200 of each). With ``caller_id`` ``None``, every presence.
        """
        all_p = self._list_entities("presence", limit=None)
        if caller_id is None:
            return all_p
        visible = {caller_id}
        for c in self._list_entities("channel", limit=None):
            members = c.get("members", [])
            if caller_id in members:
                visible.update(members)
        return [p for p in all_p if p.get("user_id") in visible]

    # --- Typing ---

    def set_typing(
        self, channel_id: str, user_id: str, caller_id: str | None = None
    ) -> dict[str, Any] | None:
        """Mark ``user_id`` typing in the channel; ``None`` when not visible."""
        if caller_id is not None and self._visible_channel(channel_id, caller_id) is None:
            return None
        key = f"{channel_id}_{user_id}"
        data = {
            "channel_id": channel_id,
            "user_id": user_id,
            "started_at": datetime.now(UTC).isoformat(),
        }
        self._store("typing", key, data)
        return data

    def clear_typing(
        self, channel_id: str, user_id: str, caller_id: str | None = None
    ) -> dict[str, Any] | None:
        """Clear ``user_id``'s typing mark; ``None`` when not visible."""
        if caller_id is not None and self._visible_channel(channel_id, caller_id) is None:
            return None
        key = f"{channel_id}_{user_id}"
        self._delete("typing", key)
        return {"cleared": True}

    def get_typing(self, channel_id: str, caller_id: str | None = None) -> dict[str, Any]:
        """Return who is typing in the channel, among every typing mark; nobody when hidden."""
        if caller_id is not None and self._visible_channel(channel_id, caller_id) is None:
            return {"channel_id": channel_id, "users": []}
        all_t = self._list_entities("typing", limit=None)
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
        """Store the user's notification level for a channel, muted until a time if given."""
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
        """Return the user's level for a channel, ``all`` when none is stored."""
        key = f"{user_id}_{channel_id}"
        p = self._load("notif_pref", key)
        return p or {
            "user_id": user_id,
            "channel_id": channel_id,
            "level": "all",
        }

    def list_notification_prefs(self, user_id: str) -> list[dict[str, Any]]:
        """Return up to 100 of the user's stored notification preferences."""
        return self._list_entities("notif_pref", user_id=user_id, limit=100)
