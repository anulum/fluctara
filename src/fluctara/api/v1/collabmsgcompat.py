# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real-time Collaboration Standalone Compatibility
"""Standalone-compatible /api/v3/collab-msg/* routes.

Mirrors the contract surface of CCW Standalone real-time
collaboration & messaging — channel CRUD, direct messages, message
send/edit/delete, reactions, pins, search, presence, typing
indicators, and notification preferences.

**Authorisation (lead first):**
- Authentication is enforced by the global ``AuthMiddleware`` (this
  prefix is not exempt), so an anonymous request is 401 before any
  handler runs. Acting identity is always the caller's token
  (``get_current_user_id`` / ``request.state.user_id``), never a
  request-body ``user_id`` — a spoofed body id is ignored.
- Read confidentiality follows the channel model
  (:func:`_can_read_channel`): public/announcement channels are open
  to any authenticated user; private and direct (DM) channels — their
  messages, member list, pins, presence and typing — are member-only.
- Per-user presence by id (``GET /presence/{user_id}``) is confidential
  to the target and their channel peers: a caller who is neither the
  target nor shares a readable channel gets an indistinguishable 404
  (mirrors the channel roster route, closing the direct-lookup bypass).

**Caveats (lead first):**
- Closed-form stub only — there is NO real WebSocket fan-out, NO
  push delivery, NO server-sent events, NO pub/sub. The standalone
  service exposes WebSockets which are intentionally NOT mirrored
  here (REST shim only).
- All state is in-memory and process-local. Restart wipes all
  channels, messages, presence, typing indicators, and notification
  preferences.
- Search is a naive substring match capped at 50 results — NO
  full-text indexing, NO ranking, NO fuzzy match.
- Presence/typing are state-only — there is NO timeout sweep, NO
  heartbeat, NO automatic offline transition.
- Tests cover record expiry and the HTTP contract. The routes provide
  no push delivery or ordering guarantee across simultaneous writes.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from fluctara.api.retention import AccountLinks, AccountOrder, AccountRecords, checked
from fluctara.api.v1.deps import get_current_user_id, require_operator

router = APIRouter(prefix="/api/v3/collab-msg", tags=["collab-msg"])


# -----------------------------------------------------------------------------
# Enums — match standalone phase57_realtime_collab module
# -----------------------------------------------------------------------------


class ChannelType(StrEnum):
    """Visibility and membership type of a compatibility channel."""

    PUBLIC = "public"
    PRIVATE = "private"
    DIRECT = "direct"
    ANNOUNCEMENT = "announcement"


class MessageType(StrEnum):
    """Payload category of a process-memory channel message."""

    TEXT = "text"
    SYSTEM = "system"
    FILE = "file"
    LINK = "link"


class PresenceStatus(StrEnum):
    """Reported process-memory availability status of a user."""

    ONLINE = "online"
    AWAY = "away"
    BUSY = "busy"
    OFFLINE = "offline"


class NotificationLevel(StrEnum):
    """Per-channel notification preference level stored in process memory."""

    ALL = "all"
    MENTIONS = "mentions"
    NONE = "none"


# -----------------------------------------------------------------------------
# In-memory state
# -----------------------------------------------------------------------------

_LOCK = RLock()
_SEARCH_LIMIT = 50
_channel_messages: dict[str, list[str]] = {}
_presence: dict[str, dict[str, Any]] = {}
_notification_prefs: AccountLinks[dict[str, Any]] = AccountLinks()
_typing: dict[str, dict[str, dict[str, Any]]] = {}
_typing_rooms: AccountOrder[str] = AccountOrder()
_memberships: AccountOrder[str] = AccountOrder()
_invites: AccountOrder[tuple[str, str]] = AccountOrder()
_reactions: AccountOrder[tuple[str, str]] = AccountOrder()


def _stop_typing(channel_id: str, user_id: str) -> None:
    """Release a typing marker and an empty channel bucket together."""
    bucket = _typing.get(channel_id)
    if bucket is not None and user_id in bucket:
        del bucket[user_id]
        _typing_rooms.discard(user_id, channel_id)
        if not bucket:
            del _typing[channel_id]


def _leave(channel: dict[str, Any], user_id: str) -> None:
    """Remove one membership without retaining its typing state."""
    channel["members"].remove(user_id)
    _memberships.discard(user_id, channel["id"])
    _stop_typing(channel["id"], user_id)


def _drop_reaction(message_id: str, emoji: str, user_id: str) -> None:
    """Drop an individual contribution, leaving other senders' reactions intact."""
    reactions = _messages[message_id]["reactions"]
    reactors = reactions[emoji]
    reactors.remove(user_id)
    if not reactors:
        del reactions[emoji]


def _unpin(message_id: str, _owner: str) -> None:
    """Take a pin out of the channel while the message is still available."""
    _channels[_messages[message_id]["channel_id"]]["pinned_message_ids"].remove(message_id)


def _release_message(message_id: str, message: dict[str, Any]) -> None:
    """Release the indices that refer to a message."""
    _pin_owners.pop(message_id, None)
    for emoji, reactors in message["reactions"].items():
        for reactor in reactors:
            _reactions.discard(reactor, (message_id, emoji))


def _retire_message(message_id: str, message: dict[str, Any]) -> None:
    """Remove a message from its room and any pins in that room."""
    _release_message(message_id, message)
    channel_id = message["channel_id"]
    if channel_id in _channel_messages:
        _channel_messages[channel_id].remove(message_id)
    channel = _channels.get(channel_id)
    if channel is not None and message_id in channel["pinned_message_ids"]:
        channel["pinned_message_ids"].remove(message_id)


def _retire_channel(channel_id: str, channel: dict[str, Any]) -> None:
    """Release all records attached to a channel, including those of other senders."""
    for member in channel["members"]:
        _memberships.discard(member, channel_id)
    for guest, inviter in channel["invited"].items():
        _invites.discard(inviter, (channel_id, guest))
    for user_id in _typing.pop(channel_id, {}):
        _typing_rooms.discard(user_id, channel_id)
    _notification_prefs.drop_target(channel_id)
    for message_id in _channel_messages.pop(channel_id):
        _release_message(message_id, _messages.pop(message_id))


_channels: AccountRecords[str, dict[str, Any]] = AccountRecords(
    lambda _, channel: channel["created_by"], _retire_channel
)
# One sender can still fill the documented search page.
_messages: AccountRecords[str, dict[str, Any]] = AccountRecords(
    lambda _, message: message["sender_id"], _retire_message, limit=_SEARCH_LIMIT
)
_pin_owners: AccountRecords[str, str] = AccountRecords(lambda _, owner: owner, _unpin)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_channel_id() -> str:
    return f"ch_{uuid.uuid4().hex[:12]}"


def _new_message_id() -> str:
    return f"msg_{uuid.uuid4().hex[:12]}"


def _parse_channel_type(value: str) -> ChannelType:
    try:
        return ChannelType(value)
    except ValueError as exc:
        raise HTTPException(400, "Invalid channel_type") from exc


def _parse_message_type(value: str) -> MessageType:
    try:
        return MessageType(value)
    except ValueError as exc:
        raise HTTPException(400, "Invalid message_type") from exc


def _parse_presence_status(value: str) -> PresenceStatus:
    try:
        return PresenceStatus(value)
    except ValueError as exc:
        raise HTTPException(400, "Invalid presence status") from exc


def _parse_notification_level(value: str) -> NotificationLevel:
    try:
        return NotificationLevel(value)
    except ValueError as exc:
        raise HTTPException(400, "Invalid notification level") from exc


def _require_channel(channel_id: str) -> dict[str, Any]:
    ch = _channels.get(channel_id)
    if ch is None:
        raise HTTPException(404, "Channel not found")
    return ch


def _require_message(message_id: str) -> dict[str, Any]:
    msg = _messages.get(message_id)
    if msg is None:
        raise HTTPException(404, "Message not found")
    return msg


# Channel types whose contents are visible to any authenticated user (a public
# directory, like a workspace's open channels). Private and direct channels are
# confidential to their member set.
_PUBLICLY_READABLE_TYPES = frozenset({ChannelType.PUBLIC.value, ChannelType.ANNOUNCEMENT.value})


def _can_read_channel(channel: dict[str, Any], user_id: str) -> bool:
    """Return whether ``user_id`` may read ``channel`` (members, or any caller for open channels).

    Private and direct channels (DMs) are readable only by a member — their
    messages, member list, pins, presence and typing state must not leak to a
    non-member who merely knows the channel id.
    """
    return channel["channel_type"] in _PUBLICLY_READABLE_TYPES or user_id in channel["members"]


def _shares_visible_channel(caller_id: str, target_id: str) -> bool:
    """Whether ``caller_id`` may see ``target_id`` through a shared channel.

    True when the two users co-inhabit a channel the caller may read — a public/
    announcement channel that lists the target, or any private/DM channel where
    both are members. This mirrors :func:`_can_read_channel`, so per-user presence
    is confidential to exactly the peers the channel model already exposes the
    target to, and never leaks to an arbitrary account that merely knows a user id.
    """
    return any(
        target_id in channel["members"] and _can_read_channel(channel, caller_id)
        for channel in _channels.values()
    )


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


#: A user id named in a request: 1–200 characters, not blank.
_UserId = Annotated[str, Field(min_length=1, max_length=200, pattern=r"\S")]


class CreateChannelRequest(BaseModel):
    """Parameters for creating a process-memory compatibility channel."""

    name: str = Field(..., min_length=1, max_length=200)
    channel_type: str
    description: str = ""
    members: list[_UserId] | None = None


class InvitationRequest(BaseModel):
    """The user a member invites into a private channel."""

    user_id: _UserId


class SendMessageRequest(BaseModel):
    """Content and metadata for posting a process-memory channel message."""

    content: str = Field(..., min_length=1)
    message_type: str = "text"
    reply_to: str | None = None


class EditMessageRequest(BaseModel):
    """Replacement content for editing an existing channel message."""

    content: str = Field(..., min_length=1)


class ReactionRequest(BaseModel):
    """Emoji identifier to attach to a channel message."""

    emoji: str = Field(..., min_length=1)


class SetPresenceRequest(BaseModel):
    """Process-memory presence status update for the authenticated caller."""

    status: str
    status_text: str = ""


class DMRequest(BaseModel):
    """Target counterparty for opening or fetching a direct channel."""

    # user_b is the *other* party (a cross-reference); the caller is the token user.
    user_b: str = Field(..., min_length=1)


class NotificationPrefRequest(BaseModel):
    """Process-memory notification level and mute window for a channel."""

    channel_id: str = Field(..., min_length=1)
    level: str = "all"
    muted_until: str | None = None


# -----------------------------------------------------------------------------
# Helpers — channel/message construction
# -----------------------------------------------------------------------------


def _build_channel(
    *,
    name: str,
    channel_type: ChannelType,
    created_by: str,
    description: str,
    members: list[str] | None,
) -> dict[str, Any]:
    others = list(dict.fromkeys(m for m in (members or []) if m != created_by))
    invited: dict[str, str] = {}
    if channel_type is ChannelType.PRIVATE:
        # Owner decision 2026-11-23: nobody is put into a private channel; the people named at
        # creation are invited by the creator and join themselves.
        invited = dict.fromkeys(others, created_by)
        others = []
    elif channel_type is ChannelType.DIRECT and len(others) != 1:
        raise HTTPException(400, "A direct channel holds the creator and exactly one other person")
    return {
        "id": _new_channel_id(),
        "name": name,
        "channel_type": channel_type.value,
        "description": description,
        "created_by": created_by,
        "members": [created_by, *others],
        "invited": invited,
        "pinned_message_ids": [],
        "archived": False,
        "created_at": _now_iso(),
    }


def _build_message(
    *,
    channel_id: str,
    sender_id: str,
    content: str,
    message_type: MessageType,
    reply_to: str | None,
) -> dict[str, Any]:
    return {
        "id": _new_message_id(),
        "channel_id": channel_id,
        "sender_id": sender_id,
        "content": content,
        "message_type": message_type.value,
        "reply_to": reply_to,
        "reactions": {},
        "edited": False,
        "deleted": False,
        "created_at": _now_iso(),
    }


def _build_presence(user_id: str, status: PresenceStatus, status_text: str) -> dict[str, Any]:
    return {
        "user_id": user_id,
        "status": status.value,
        "status_text": status_text,
        "last_seen": _now_iso(),
    }


def _build_pref(
    user_id: str,
    channel_id: str,
    level: NotificationLevel,
    muted_until: str | None,
) -> dict[str, Any]:
    return {
        "user_id": user_id,
        "channel_id": channel_id,
        "level": level.value,
        "muted_until": muted_until,
    }


# -----------------------------------------------------------------------------
# Routes — status & channels
# -----------------------------------------------------------------------------


@router.get("/status")
def collab_status(_operator: str = Depends(require_operator)) -> dict[str, Any]:
    """Report channel, message and presence counts across the platform; operators only.

    Availability is answered for everyone by the public ``/health`` route; these counts
    say how many channels exist, how many messages have been sent and how many people are
    online, which is platform state rather than anything a member needs.
    """
    with _LOCK:
        active = sum(1 for c in _channels.values() if not c["archived"])
        online = sum(1 for p in _presence.values() if p["status"] == PresenceStatus.ONLINE.value)
        return {
            "status": "operational",
            "phase": 57,
            "total_channels": len(_channels),
            "active_channels": active,
            "total_messages": len(_messages),
            "online_users": online,
        }


@router.post("/channels")
def create_channel(
    request: CreateChannelRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Create a process-memory channel owned by the authenticated caller."""
    ct = _parse_channel_type(request.channel_type)
    channel = _build_channel(
        name=request.name,
        channel_type=ct,
        created_by=user_id,
        description=request.description,
        members=request.members,
    )
    with _LOCK:
        _channels[channel["id"]] = checked(channel)
        _channel_messages[channel["id"]] = []
    return channel


@router.get("/channels")
def list_channels(
    channel_type: str | None = Query(None),
    member_id: str | None = Query(None),
    include_archived: bool = Query(False),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List process-memory channels readable by the caller with optional filters."""
    ct: ChannelType | None = _parse_channel_type(channel_type) if channel_type else None
    with _LOCK:
        # A private/direct channel a caller is not a member of must not appear in
        # the directory (its name, members and metadata are confidential).
        results = [c for c in _channels.values() if _can_read_channel(c, user_id)]
        if not include_archived:
            results = [c for c in results if not c["archived"]]
        if ct is not None:
            results = [c for c in results if c["channel_type"] == ct.value]
        if member_id is not None:
            results = [c for c in results if member_id in c["members"]]
    return {"channels": results, "count": len(results)}


@router.get("/channels/{channel_id}")
def get_channel(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return one process-memory channel readable by the caller, else 404."""
    with _LOCK:
        ch = _require_channel(channel_id)
        if not _can_read_channel(ch, user_id):
            raise HTTPException(404, "Channel not found")
        return ch


@router.post("/channels/{channel_id}/join")
def join_channel(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Add the caller to an open channel or an invited private channel."""
    with _LOCK:
        ch = _require_channel(channel_id)
        private = ch["channel_type"] == ChannelType.PRIVATE.value
        # Only a pending invitation admits a non-member to a private channel; to anyone else it
        # is missing, as on /api/v1/collab — checked before the archived state, which it would
        # otherwise reveal.
        if private and user_id not in ch["members"] and user_id not in ch["invited"]:
            raise HTTPException(404, "Channel not found")
        if ch["archived"]:
            raise HTTPException(400, "Cannot join channel")
        if ch["channel_type"] == ChannelType.DIRECT.value:
            raise HTTPException(400, "Cannot join channel")
        if user_id not in ch["members"]:
            invitations = dict(ch["invited"])
            inviter = invitations.pop(user_id, None)
            checked({**ch, "invited": invitations, "members": [*ch["members"], user_id]})
            if inviter is not None:
                _invites.discard(inviter, (channel_id, user_id))
                del ch["invited"][user_id]
            if user_id != ch["created_by"]:
                oldest = _memberships.add(user_id, channel_id)
                if oldest is not None:
                    _leave(_channels[oldest], user_id)
            ch["members"].append(user_id)
    return {"channel_id": channel_id, "user_id": user_id, "joined": True}


@router.post("/channels/{channel_id}/invitations")
def invite_member(
    channel_id: str,
    request: InvitationRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Invite a user into a private channel the caller belongs to.

    404 for a channel the caller cannot read, 403 for a non-member of an open channel, 400 for
    an open or a direct channel (a direct channel's two people are fixed at creation) or an
    invitee already a member or invited.
    """
    with _LOCK:
        ch = _require_channel(channel_id)
        if not _can_read_channel(ch, user_id):
            raise HTTPException(404, "Channel not found")
        if user_id not in ch["members"]:
            raise HTTPException(403, "Only a channel member can invite")
        if ch["channel_type"] != ChannelType.PRIVATE.value:
            raise HTTPException(400, "Only a private channel takes invitations")
        if request.user_id in ch["members"] or request.user_id in ch["invited"]:
            raise HTTPException(400, "That user is already a member or already invited")
        invitations = {**ch["invited"], request.user_id: user_id}
        checked({**ch, "invited": invitations})
        oldest = _invites.add(user_id, (channel_id, request.user_id))
        if oldest is not None:
            previous, guest = oldest
            del _channels[previous]["invited"][guest]
        ch["invited"][request.user_id] = user_id
        return ch


@router.delete("/channels/{channel_id}/invitations/{invitee_id}")
def revoke_invitation(
    channel_id: str,
    invitee_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Withdraw a pending invitation; the inviter or the channel creator only (else 403)."""
    with _LOCK:
        ch = _channels.get(channel_id)
        # A missing channel, a hidden one and a missing invitation answer alike (no oracle).
        if ch is None or not _can_read_channel(ch, user_id) or invitee_id not in ch["invited"]:
            raise HTTPException(404, "Invitation not found")
        if user_id not in (ch["invited"][invitee_id], ch["created_by"]):
            raise HTTPException(403, "Only the inviter or the channel creator can revoke it")
        inviter = ch["invited"].pop(invitee_id)
        _invites.discard(inviter, (channel_id, invitee_id))
        return ch


@router.delete("/channels/{channel_id}/members/{member_id}")
def remove_member(
    channel_id: str,
    member_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Remove another member from a private channel; its creator only (else 403).

    400 for an open or a direct channel, or for the creator themself; 404 for a channel the
    caller cannot read or someone who is not a member.
    """
    with _LOCK:
        ch = _channels.get(channel_id)
        # A missing channel and a hidden one answer alike (no oracle).
        if ch is None or not _can_read_channel(ch, user_id):
            raise HTTPException(404, "Member not found")
        if ch["created_by"] != user_id:
            raise HTTPException(403, "Only the channel creator can remove a member")
        if ch["channel_type"] != ChannelType.PRIVATE.value:
            raise HTTPException(400, "Only a private channel's members can be removed")
        if member_id == user_id:
            raise HTTPException(400, "The creator leaves the channel instead")
        if member_id not in ch["members"]:
            raise HTTPException(404, "Member not found")
        _leave(ch, member_id)
        return ch


@router.get("/invitations")
def list_invitations(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return the caller's pending invitations: channel id, name, type and who invited them."""
    with _LOCK:
        invitations = [
            {
                "channel_id": c["id"],
                "name": c["name"],
                "channel_type": c["channel_type"],
                "invited_by": c["invited"][user_id],
            }
            for c in _channels.values()
            if user_id in c["invited"]
        ]
    return {"invitations": invitations, "count": len(invitations)}


@router.post("/channels/{channel_id}/leave")
def leave_channel(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Remove the caller from a readable process-memory channel."""
    with _LOCK:
        ch = _require_channel(channel_id)
        if not _can_read_channel(ch, user_id):
            # A private or direct channel the caller is not in is missing to them.
            raise HTTPException(404, "Channel not found")
        if user_id not in ch["members"]:
            raise HTTPException(400, "Cannot leave channel")
        _leave(ch, user_id)
    return {"channel_id": channel_id, "user_id": user_id, "left": True}


@router.post("/channels/{channel_id}/archive")
def archive_channel(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Archive a process-memory channel when the caller is a member."""
    with _LOCK:
        ch = _require_channel(channel_id)
        # Archiving disables the channel (blocks sends) — a destructive action
        # reserved for members; a non-member is refused as if the channel were
        # missing so ids stay unprobeable.
        if user_id not in ch["members"]:
            raise HTTPException(404, "Channel not found")
        ch["archived"] = True
    return {"channel_id": channel_id, "archived": True}


@router.post("/dm")
def get_or_create_dm(
    request: DMRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return an existing direct channel with ``user_b`` or create one in process memory."""
    with _LOCK:
        for ch in _channels.values():
            if ch["channel_type"] == ChannelType.DIRECT.value and set(ch["members"]) == {
                user_id,
                request.user_b,
            }:
                return ch
        channel = _build_channel(
            name=f"dm-{user_id}-{request.user_b}",
            channel_type=ChannelType.DIRECT,
            created_by=user_id,
            description="",
            members=[user_id, request.user_b],
        )
        _channels[channel["id"]] = checked(channel)
        _channel_messages[channel["id"]] = []
    return channel


# -----------------------------------------------------------------------------
# Routes — messages
# -----------------------------------------------------------------------------


@router.post("/channels/{channel_id}/messages")
def send_message(
    channel_id: str,
    request: SendMessageRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record a process-memory message in an unarchived channel the caller belongs to."""
    mt = _parse_message_type(request.message_type)
    with _LOCK:
        ch = _require_channel(channel_id)
        if ch["archived"]:
            raise HTTPException(400, "Cannot send (channel archived or not a member)")
        if user_id not in ch["members"]:
            raise HTTPException(400, "Cannot send (channel archived or not a member)")
        msg = _build_message(
            channel_id=channel_id,
            sender_id=user_id,
            content=request.content,
            message_type=mt,
            reply_to=request.reply_to,
        )
        _messages[msg["id"]] = checked(msg)
        _channel_messages.setdefault(channel_id, []).append(msg["id"])
    return msg


@router.get("/channels/{channel_id}/messages")
def get_channel_messages(
    channel_id: str,
    limit: int = Query(50, ge=1, le=500),
    before_id: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return recent non-deleted process-memory messages in a readable channel."""
    with _LOCK:
        ch = _require_channel(channel_id)
        # Message history is confidential to a private/direct channel's members.
        if not _can_read_channel(ch, user_id):
            raise HTTPException(404, "Channel not found")
        msg_ids = list(_channel_messages.get(channel_id, []))
        if before_id and before_id in msg_ids:
            idx = msg_ids.index(before_id)
            msg_ids = msg_ids[:idx]
        msg_ids = msg_ids[-limit:]
        msgs = [
            _messages[mid] for mid in msg_ids if mid in _messages and not _messages[mid]["deleted"]
        ]
    return {"messages": msgs, "count": len(msgs)}


# Static /messages/search registered before dynamic /messages/{message_id}*
# routes so the search literal is matched first. (FastAPI checks routes in
# registration order; PUT/DELETE on /messages/{id} would not intercept GET
# /messages/search anyway, but ordering keeps the contract explicit.)
@router.get("/messages/search")
def search_messages(
    query: str = Query(..., min_length=1),
    channel_id: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Search process-memory messages in readable channels by substring (max 50)."""
    q = query.lower()
    with _LOCK:
        candidates = list(_messages.values())
        # Search only spans channels the caller may read — a substring query must
        # never surface a private channel's or DM's message content to an outsider.
        readable = {cid for cid, ch in _channels.items() if _can_read_channel(ch, user_id)}
    results: list[dict[str, Any]] = []
    for msg in candidates:
        if msg["deleted"]:
            continue
        if msg["channel_id"] not in readable:
            continue
        if channel_id and msg["channel_id"] != channel_id:
            continue
        if q in msg["content"].lower():
            results.append(msg)
    capped = results[:_SEARCH_LIMIT]
    return {"messages": capped, "count": len(capped)}


@router.put("/messages/{message_id}")
def edit_message(
    message_id: str,
    request: EditMessageRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Edit the content of an undeleted process-memory message sent by the caller."""
    with _LOCK:
        msg = _require_message(message_id)
        if msg["sender_id"] != user_id or msg["deleted"]:
            raise HTTPException(400, "Cannot edit (not found, not sender, or deleted)")
        _messages[message_id] = checked({**msg, "content": request.content, "edited": True})
    return {"message_id": message_id, "edited": True}


@router.delete("/messages/{message_id}")
def delete_message(
    message_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Soft-delete a process-memory message sent by the caller."""
    with _LOCK:
        msg = _require_message(message_id)
        if msg["sender_id"] != user_id:
            raise HTTPException(400, "Cannot delete (not found or not sender)")
        msg["deleted"] = True
    return {"message_id": message_id, "deleted": True}


@router.post("/messages/{message_id}/reactions")
def add_reaction(
    message_id: str,
    request: ReactionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Attach an emoji reaction from the caller to a readable message."""
    with _LOCK:
        msg = _require_message(message_id)
        if msg["deleted"]:
            raise HTTPException(404, "Message not found")
        # Reacting requires read access to the message's channel — a non-member
        # must not touch (or confirm the existence of) a private message.
        ch = _channels.get(msg["channel_id"])
        if ch is None or not _can_read_channel(ch, user_id):
            raise HTTPException(404, "Message not found")
        bucket = msg["reactions"].get(request.emoji, [])
        if user_id not in bucket:
            reactions = {**msg["reactions"], request.emoji: [*bucket, user_id]}
            checked({**msg, "reactions": reactions})
            oldest = _reactions.add(user_id, (message_id, request.emoji))
            if oldest is not None:
                _drop_reaction(*oldest, user_id)
            msg["reactions"].setdefault(request.emoji, []).append(user_id)
    return {"message_id": message_id, "emoji": request.emoji, "added": True}


@router.delete("/messages/{message_id}/reactions")
def remove_reaction(
    message_id: str,
    emoji: str = Query(...),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Remove the caller's emoji reaction from a process-memory message."""
    with _LOCK:
        msg = _require_message(message_id)
        bucket = msg["reactions"].get(emoji)
        if not bucket or user_id not in bucket:
            raise HTTPException(404, "Reaction not found")
        _drop_reaction(message_id, emoji, user_id)
        _reactions.discard(user_id, (message_id, emoji))
    return {"message_id": message_id, "emoji": emoji, "removed": True}


@router.post("/messages/{message_id}/pin")
def pin_message(
    message_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Pin an undeleted message inside a channel the caller belongs to."""
    with _LOCK:
        msg = _require_message(message_id)
        ch = _channels.get(msg["channel_id"])
        if ch is None:
            raise HTTPException(400, "Cannot pin")
        # Pinning mutates the channel — reserved for members; a non-member is
        # refused as if the message did not exist.
        if user_id not in ch["members"]:
            raise HTTPException(404, "Message not found")
        if msg["deleted"]:
            raise HTTPException(400, "Cannot pin")
        if message_id not in ch["pinned_message_ids"]:
            checked({**ch, "pinned_message_ids": [*ch["pinned_message_ids"], message_id]})
            _pin_owners[message_id] = user_id
            ch["pinned_message_ids"].append(message_id)
    return {"message_id": message_id, "pinned": True}


@router.post("/messages/{message_id}/unpin")
def unpin_message(
    message_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Unpin a message inside a channel the caller belongs to."""
    with _LOCK:
        msg = _require_message(message_id)
        ch = _channels.get(msg["channel_id"])
        if ch is None:
            raise HTTPException(400, "Cannot unpin")
        if user_id not in ch["members"]:
            raise HTTPException(404, "Message not found")
        if message_id not in ch["pinned_message_ids"]:
            raise HTTPException(400, "Cannot unpin")
        ch["pinned_message_ids"].remove(message_id)
        del _pin_owners[message_id]
    return {"message_id": message_id, "unpinned": True}


@router.get("/channels/{channel_id}/pins")
def get_pinned_messages(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return pinned process-memory messages in a readable channel."""
    with _LOCK:
        ch = _require_channel(channel_id)
        if not _can_read_channel(ch, user_id):
            raise HTTPException(404, "Channel not found")
        msgs = [_messages[mid] for mid in ch["pinned_message_ids"] if mid in _messages]
    return {"messages": msgs, "count": len(msgs)}


# -----------------------------------------------------------------------------
# Routes — presence & typing
# -----------------------------------------------------------------------------


@router.post("/presence")
def set_presence(
    request: SetPresenceRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Store the caller's process-memory presence status without push fan-out."""
    status = _parse_presence_status(request.status)
    with _LOCK:
        pres = checked(_build_presence(user_id, status, request.status_text))
        _presence[user_id] = pres
    return pres


@router.get("/presence/{user_id}")
def get_presence(
    user_id: str,
    caller_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return a user's presence — the caller's own, or a channel peer's.

    Presence (status, status text, last-seen) is confidential to the user and
    the peers who share a readable channel with them, mirroring the channel
    confidentiality model (:func:`_can_read_channel`). A caller who is neither
    the target nor a channel peer gets an indistinguishable 404 — the same as an
    unknown user — so presence and last-seen never leak to an arbitrary account
    that merely knows a user id. (The sibling ``/channels/{id}/presence`` route
    already enforces this for the channel roster; this closes the direct
    by-id lookup that bypassed it.)
    """
    with _LOCK:
        pres = _presence.get(user_id)
        if pres is None or not (
            user_id == caller_id or _shares_visible_channel(caller_id, user_id)
        ):
            raise HTTPException(404, "User presence not found")
        return pres


@router.get("/channels/{channel_id}/presence")
def get_channel_presence(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return recorded presence entries for members of a readable channel."""
    with _LOCK:
        ch = _require_channel(channel_id)
        if not _can_read_channel(ch, user_id):
            raise HTTPException(404, "Channel not found")
        members = list(ch["members"])
        preses = [_presence[uid] for uid in members if uid in _presence]
    return {"presence": preses, "count": len(preses)}


@router.post("/channels/{channel_id}/typing")
def set_typing(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Mark the caller as typing in a readable process-memory channel."""
    with _LOCK:
        ch = _require_channel(channel_id)
        if not _can_read_channel(ch, user_id):
            raise HTTPException(404, "Channel not found")
        oldest = _typing_rooms.add(user_id, channel_id)
        if oldest is not None:
            _stop_typing(oldest, user_id)
        _typing.setdefault(channel_id, {})[user_id] = {
            "user_id": user_id,
            "channel_id": channel_id,
            "started_at": _now_iso(),
        }
    return {"typing": True}


@router.delete("/channels/{channel_id}/typing")
def clear_typing(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Clear the caller's process-memory typing indicator for a channel."""
    with _LOCK:
        _stop_typing(channel_id, user_id)
    return {"typing": False}


@router.get("/channels/{channel_id}/typing")
def get_typing(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return user identifiers currently marked typing in a readable channel."""
    with _LOCK:
        ch = _require_channel(channel_id)
        if not _can_read_channel(ch, user_id):
            raise HTTPException(404, "Channel not found")
        bucket = _typing.get(channel_id, {})
        users = list(bucket.keys())
    return {"typing_users": users}


# -----------------------------------------------------------------------------
# Routes — notification preferences
# -----------------------------------------------------------------------------


@router.post("/notifications")
def set_notification_pref(
    request: NotificationPrefRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Store the caller's process-memory notification preference for a channel."""
    level = _parse_notification_level(request.level)
    pref = _build_pref(user_id, request.channel_id, level, request.muted_until)
    with _LOCK:
        _notification_prefs.put(user_id, request.channel_id, checked(pref))
    return pref


@router.get("/notifications/{path_user_id}")
def get_user_prefs(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's process-memory channel notification preferences."""
    # Notification preferences are private; serve the token user's own prefs.
    del path_user_id
    with _LOCK:
        prefs = _notification_prefs.for_writer(user_id)
    return {"preferences": prefs, "count": len(prefs)}


def _erase_channels(user_id: str) -> int:
    """Remove the caller's channels and all memberships and invitations left elsewhere."""
    removed = 0
    drop_channels = [
        cid
        for cid, ch in _channels.items()
        if ch.get("created_by") == user_id
        or (ch.get("channel_type") == ChannelType.DIRECT.value and user_id in ch["members"])
    ]
    for cid in drop_channels:
        removed += 1 + len(_channel_messages[cid])
        _retire_channel(cid, _channels.pop(cid))

    for cid, ch in list(_channels.items()):
        if user_id in ch["members"]:
            _leave(ch, user_id)
            removed += 1
        inv_drop = [
            invitee
            for invitee, inviter in ch["invited"].items()
            if invitee == user_id or inviter == user_id
        ]
        for invitee in inv_drop:
            inviter = ch["invited"].pop(invitee)
            _invites.discard(inviter, (cid, invitee))
            removed += 1
        if (
            ch.get("channel_type") == ChannelType.PRIVATE.value
            and not ch["members"]
            and not ch["invited"]
        ):
            removed += 1 + len(_channel_messages[cid])
            _retire_channel(cid, _channels.pop(cid))
    return removed


def _erase_contributions(user_id: str) -> int:
    """Release messages and remove the user's pins and reactions on surviving posts."""
    removed = 0
    for mid in _messages.keys_for(user_id):
        _retire_message(mid, _messages.pop(mid))
        removed += 1
    for mid in _pin_owners.keys_for(user_id):
        _unpin(mid, _pin_owners.pop(mid))
        removed += 1
    for mid, emoji in _reactions.forget(user_id):
        _drop_reaction(mid, emoji, user_id)
        removed += 1
    return removed


def erase_user_data(user_id: str) -> int:
    """Erase all process-memory collaboration records belonging to ``user_id``.

    Clears presence, notification preferences, typing indicators, channels
    created by or direct-messaged with ``user_id``, memberships and pending
    invitations in surviving channels, messages sent by ``user_id`` (including
    pins), and reactions left on other messages under :data:`_LOCK`.
    """
    removed = 0
    with _LOCK:
        if _presence.pop(user_id, None) is not None:
            removed += 1

        removed += len(_notification_prefs.forget(user_id))
        for cid in _typing_rooms.keys_for(user_id):
            _stop_typing(cid, user_id)
            removed += 1
        return removed + _erase_channels(user_id) + _erase_contributions(user_id)
