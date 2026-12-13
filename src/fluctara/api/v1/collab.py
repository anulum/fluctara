# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Collab
"""REST endpoints for real-time collaboration — ORM-backed.

Every channel- or message-scoped route binds the authenticated caller (never a
client-supplied id) and forwards it to the engine as ``caller_id``. The engine
enforces the workspace-directory model — public / announcement channels are open,
private / direct channels are confidential to their members — folding a resource
the caller may not see into a 404 (its existence is not leaked) and raising
``CollabForbidden`` (translated to 403 here) for an action whose role the caller
lacks. Without this, any authenticated user could read a private channel's
history and roster, rewrite or delete another member's message, or archive a
channel they did not create.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.collab.orm_workspace import CollabForbidden, CollabRefused, ORMCollabWorkspace
from fluctara.db.deps import Session, get_db

router = APIRouter(prefix="/api/v1/collab", tags=["collab"])


def _engine(db: Session = Depends(get_db)) -> ORMCollabWorkspace:
    """Bind the collaboration workspace to the request's database session."""
    return ORMCollabWorkspace(db=db)


@contextmanager
def _forbidden_as_403() -> Iterator[None]:
    """Translate an engine authorisation refusal into HTTP 403.

    The engine raises :class:`CollabForbidden` when the caller may see a resource
    but lacks the role for the mutation (not the author, creator or a member). A
    resource the caller may not see at all is never raised here — it folds to
    ``None`` and the route returns 404, so a private channel is not disclosed.
    :class:`CollabRefused` (an action that does not apply to the channel or member,
    such as inviting into an open channel) becomes HTTP 400.
    """
    try:
        yield
    except CollabForbidden as exc:
        raise HTTPException(403, str(exc)) from None
    except CollabRefused as exc:
        raise HTTPException(400, str(exc)) from None


class ChannelRequest(BaseModel):
    """Specify the channel name, visibility type and initial topic."""

    name: str
    channel_type: str = "public"
    topic: str = ""


class InvitationRequest(BaseModel):
    """Identify the user to invite into a private or direct channel."""

    user_id: str = Field(..., min_length=1, max_length=200, pattern=r"\S")


class MessageRequest(BaseModel):
    """Supply message text, its destination channel and an optional thread."""

    channel_id: str
    content: str
    thread_id: str | None = None


class EditMessageRequest(BaseModel):
    """Supply replacement text for a message the caller wrote."""

    content: str


class ReactionRequest(BaseModel):
    """Identify the emoji the caller wants to add to a message."""

    emoji: str


class PresenceRequest(BaseModel):
    """Set the caller's presence status, defaulting to online."""

    status: str = "online"


class TypingRequest(BaseModel):
    """Represent a typing signal with no payload fields."""

    pass


class NotifPrefRequest(BaseModel):
    """Specify a channel's notification level and optional mute deadline."""

    channel_id: str
    level: str = "all"
    muted_until: str | None = None


# --- Channels ---


@router.post("/channels")
def create_channel(
    req: ChannelRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Create a channel with the caller as its first member."""
    return eng.create_channel(req.name, req.channel_type, user_id, req.topic)


@router.get("/channels")
def list_channels(
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """List the channels the caller belongs to, including archived memberships."""
    return {"channels": eng.list_channels(user_id)}


@router.get("/channels/{channel_id}")
def get_channel(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Return channel details or 404 if the channel is missing or hidden."""
    ch = eng.get_channel(channel_id, user_id)
    if not ch:
        raise HTTPException(404, "Channel not found")
    return ch


@router.post("/channels/{channel_id}/join")
def join_channel(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Join an open channel or accept a pending invitation to a private or direct channel."""
    ch = eng.join_channel(channel_id, user_id)
    if not ch:
        raise HTTPException(404, "Channel not found")
    return ch


@router.post("/channels/{channel_id}/invitations")
def invite_member(
    channel_id: str,
    req: InvitationRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Invite a user into a private or direct channel the caller belongs to.

    404 for a channel the caller cannot see, 403 for a non-member, 400 for an open channel, an
    invitee already a member or invited, or a direct channel past two people.
    """
    with _forbidden_as_403():
        ch = eng.invite_member(channel_id, req.user_id, user_id)
    if not ch:
        raise HTTPException(404, "Channel not found")
    return ch


@router.delete("/channels/{channel_id}/invitations/{invitee_id}")
def revoke_invitation(
    channel_id: str,
    invitee_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Withdraw a pending invitation; the inviter or the channel creator only (else 403)."""
    with _forbidden_as_403():
        ch = eng.revoke_invitation(channel_id, invitee_id, user_id)
    if not ch:
        raise HTTPException(404, "Invitation not found")
    return ch


@router.delete("/channels/{channel_id}/members/{member_id}")
def remove_member(
    channel_id: str,
    member_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Remove another member from a private channel; its creator only (else 403).

    400 for an open or a direct channel, or for the creator themself; 404 for a channel the
    caller cannot see or someone who is not a member.
    """
    with _forbidden_as_403():
        ch = eng.remove_member(channel_id, member_id, user_id)
    if not ch:
        raise HTTPException(404, "Member not found")
    return ch


@router.get("/invitations")
def list_invitations(
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Return the caller's pending invitations: channel id, name, type and who invited them."""
    return {"invitations": eng.list_invitations(user_id)}


@router.post("/channels/{channel_id}/leave")
def leave_channel(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Remove the caller from the channel roster."""
    ch = eng.leave_channel(channel_id, user_id)
    if not ch:
        raise HTTPException(404, "Channel not found")
    return ch


@router.post("/channels/{channel_id}/archive")
def archive_channel(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Mark a channel as archived if the caller created it."""
    with _forbidden_as_403():
        ch = eng.archive_channel(channel_id, user_id)
    if not ch:
        raise HTTPException(404, "Channel not found")
    return ch


@router.patch("/channels/{channel_id}/topic")
def set_topic(
    channel_id: str,
    topic: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Replace the topic using the topic query parameter. Only members can change it."""
    with _forbidden_as_403():
        ch = eng.set_topic(channel_id, topic, user_id)
    if not ch:
        raise HTTPException(404, "Channel not found")
    return ch


# --- Messages ---


@router.post("/messages")
def send_message(
    req: MessageRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Post as a channel member, optionally within a thread."""
    with _forbidden_as_403():
        msg = eng.send_message(
            req.channel_id, user_id, req.content, req.thread_id, caller_id=user_id
        )
    if not msg:
        raise HTTPException(404, "Channel not found")
    return msg


@router.patch("/messages/{message_id}")
def edit_message(
    message_id: str,
    req: EditMessageRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Replace the caller's own message text and record the edit time."""
    with _forbidden_as_403():
        msg = eng.edit_message(message_id, req.content, user_id)
    if not msg:
        raise HTTPException(404, "Message not found")
    return msg


@router.delete("/messages/{message_id}")
def delete_message(
    message_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Delete a visible message written by the caller."""
    with _forbidden_as_403():
        deleted = eng.delete_message(message_id, user_id)
    if not deleted:
        raise HTTPException(404, "Message not found")
    return {"deleted": True}


@router.get("/channels/{channel_id}/messages")
def get_messages(
    channel_id: str,
    limit: int = Query(50, ge=1, le=200),
    thread_id: str | None = None,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Return the channel's newest ``limit`` messages (of a thread if given), newest first.

    A channel the caller may not read answers with no messages.
    """
    return {"messages": eng.get_messages(channel_id, limit, thread_id, user_id)}


@router.post("/messages/{message_id}/reactions")
def add_reaction(
    message_id: str,
    req: ReactionRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Add the caller's emoji reaction to a visible message."""
    msg = eng.add_reaction(message_id, user_id, req.emoji, caller_id=user_id)
    if not msg:
        raise HTTPException(404, "Message not found")
    return msg


@router.delete("/messages/{message_id}/reactions")
def remove_reaction(
    message_id: str,
    emoji: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Remove the caller's reaction identified by the emoji query parameter."""
    msg = eng.remove_reaction(message_id, user_id, emoji, caller_id=user_id)
    if not msg:
        raise HTTPException(404, "Message not found")
    return msg


@router.post("/messages/{message_id}/pin")
def pin_message(
    message_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Pin a message in a channel the caller belongs to."""
    with _forbidden_as_403():
        msg = eng.pin_message(message_id, user_id)
    if not msg:
        raise HTTPException(404, "Message not found")
    return msg


@router.post("/messages/{message_id}/unpin")
def unpin_message(
    message_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Clear a message pin in a channel the caller belongs to."""
    with _forbidden_as_403():
        msg = eng.unpin_message(message_id, user_id)
    if not msg:
        raise HTTPException(404, "Message not found")
    return msg


@router.get("/search")
def search_messages(
    query: str,
    channel_id: str | None = None,
    limit: int = Query(20, ge=1, le=100),
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Return the newest ``limit`` messages containing ``query`` in channels the caller may read."""
    return {"results": eng.search_messages(query, channel_id, limit, user_id)}


# --- Presence ---


@router.post("/presence")
def update_presence(
    req: PresenceRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Record the caller's status and refresh the last-seen time."""
    return eng.update_presence(user_id, req.status)


@router.get("/presence")
def get_presence(
    user_id: str | None = None,
    caller_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """List visible presence records or look up one user, treating hidden users as offline."""
    # FastAPI matches path and method only. A separate list handler would be shadowed.
    if user_id is None:
        return {"presence": eng.list_presence(caller_id)}
    presence = eng.get_presence(user_id, caller_id)
    if presence is None:
        # Presence is not a resource whose absence is an error: a user with no
        # stored record — or one the caller may not observe — is simply offline.
        # Report the default (matching the update_presence shape) with 200.
        return {"user_id": user_id, "status": "offline", "last_seen": None}
    return presence


# --- Typing ---


@router.post("/channels/{channel_id}/typing")
def set_typing(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Mark the caller as typing in a visible channel."""
    res = eng.set_typing(channel_id, user_id, caller_id=user_id)
    if res is None:
        raise HTTPException(404, "Channel not found")
    return res


@router.delete("/channels/{channel_id}/typing")
def clear_typing(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Clear the caller's typing indicator in a visible channel."""
    res = eng.clear_typing(channel_id, user_id, caller_id=user_id)
    if res is None:
        raise HTTPException(404, "Channel not found")
    return res


@router.get("/channels/{channel_id}/typing")
def get_typing(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """List typing indicators, returning an empty list for a hidden channel."""
    return eng.get_typing(channel_id, user_id)


# --- Notification Preferences ---


@router.post("/notifications/prefs")
def set_notification_pref(
    req: NotifPrefRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Save the caller's notification level and optional mute deadline for a channel."""
    return eng.set_notification_pref(user_id, req.channel_id, req.level, req.muted_until)


@router.get("/notifications/prefs/{channel_id}")
def get_notification_pref(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """Return the caller's channel preference, defaulting to all notifications."""
    return eng.get_notification_pref(user_id, channel_id)


@router.get("/notifications/prefs")
def list_notification_prefs(
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabWorkspace = Depends(_engine),
) -> Any:
    """List the caller's saved channel notification preferences."""
    return {"prefs": eng.list_notification_prefs(user_id)}
