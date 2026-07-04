# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Collab
"""REST endpoints for real-time collaboration — ORM-backed."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from fluctara.api.v1.deps import get_current_user_id
from fluctara.collab.orm_engine import ORMCollabEngine
from fluctara.db.deps import Session, get_db

router = APIRouter(prefix="/api/v1/collab", tags=["collab"])


def _engine(db: Session = Depends(get_db)) -> ORMCollabEngine:
    return ORMCollabEngine(db=db)


class ChannelRequest(BaseModel):
    name: str
    channel_type: str = "public"
    topic: str = ""


class MessageRequest(BaseModel):
    channel_id: str
    content: str
    thread_id: str | None = None


class EditMessageRequest(BaseModel):
    content: str


class ReactionRequest(BaseModel):
    emoji: str


class PresenceRequest(BaseModel):
    status: str = "online"


class TypingRequest(BaseModel):
    pass


class NotifPrefRequest(BaseModel):
    channel_id: str
    level: str = "all"
    muted_until: str | None = None


# --- Channels ---


@router.post("/channels")
def create_channel(
    req: ChannelRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabEngine = Depends(_engine),
) -> Any:
    return eng.create_channel(req.name, req.channel_type, user_id, req.topic)


@router.get("/channels")
def list_channels(
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabEngine = Depends(_engine),
) -> Any:
    return {"channels": eng.list_channels(user_id)}


@router.get("/channels/{channel_id}")
def get_channel(channel_id: str, eng: ORMCollabEngine = Depends(_engine)) -> Any:
    ch = eng.get_channel(channel_id)
    if not ch:
        raise HTTPException(404, "Channel not found")
    return ch


@router.post("/channels/{channel_id}/join")
def join_channel(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabEngine = Depends(_engine),
) -> Any:
    ch = eng.join_channel(channel_id, user_id)
    if not ch:
        raise HTTPException(404, "Channel not found")
    return ch


@router.post("/channels/{channel_id}/leave")
def leave_channel(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabEngine = Depends(_engine),
) -> Any:
    ch = eng.leave_channel(channel_id, user_id)
    if not ch:
        raise HTTPException(404, "Channel not found")
    return ch


@router.post("/channels/{channel_id}/archive")
def archive_channel(channel_id: str, eng: ORMCollabEngine = Depends(_engine)) -> Any:
    ch = eng.archive_channel(channel_id)
    if not ch:
        raise HTTPException(404, "Channel not found")
    return ch


@router.patch("/channels/{channel_id}/topic")
def set_topic(
    channel_id: str,
    topic: str,
    eng: ORMCollabEngine = Depends(_engine),
) -> Any:
    ch = eng.set_topic(channel_id, topic)
    if not ch:
        raise HTTPException(404, "Channel not found")
    return ch


# --- Messages ---


@router.post("/messages")
def send_message(
    req: MessageRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabEngine = Depends(_engine),
) -> Any:
    msg = eng.send_message(req.channel_id, user_id, req.content, req.thread_id)
    if not msg:
        raise HTTPException(404, "Channel not found")
    return msg


@router.patch("/messages/{message_id}")
def edit_message(
    message_id: str,
    req: EditMessageRequest,
    eng: ORMCollabEngine = Depends(_engine),
) -> Any:
    msg = eng.edit_message(message_id, req.content)
    if not msg:
        raise HTTPException(404, "Message not found")
    return msg


@router.delete("/messages/{message_id}")
def delete_message(message_id: str, eng: ORMCollabEngine = Depends(_engine)) -> Any:
    if not eng.delete_message(message_id):
        raise HTTPException(404, "Message not found")
    return {"deleted": True}


@router.get("/channels/{channel_id}/messages")
def get_messages(
    channel_id: str,
    limit: int = 50,
    thread_id: str | None = None,
    eng: ORMCollabEngine = Depends(_engine),
) -> Any:
    return {"messages": eng.get_messages(channel_id, limit, thread_id)}


@router.post("/messages/{message_id}/reactions")
def add_reaction(
    message_id: str,
    req: ReactionRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabEngine = Depends(_engine),
) -> Any:
    msg = eng.add_reaction(message_id, user_id, req.emoji)
    if not msg:
        raise HTTPException(404, "Message not found")
    return msg


@router.delete("/messages/{message_id}/reactions")
def remove_reaction(
    message_id: str,
    emoji: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabEngine = Depends(_engine),
) -> Any:

    msg = eng.remove_reaction(message_id, user_id, emoji)
    if not msg:
        raise HTTPException(404, "Message not found")
    return msg


@router.post("/messages/{message_id}/pin")
def pin_message(message_id: str, eng: ORMCollabEngine = Depends(_engine)) -> Any:
    msg = eng.pin_message(message_id)
    if not msg:
        raise HTTPException(404, "Message not found")
    return msg


@router.post("/messages/{message_id}/unpin")
def unpin_message(message_id: str, eng: ORMCollabEngine = Depends(_engine)) -> Any:
    msg = eng.unpin_message(message_id)
    if not msg:
        raise HTTPException(404, "Message not found")
    return msg


@router.get("/search")
def search_messages(
    query: str,
    channel_id: str | None = None,
    limit: int = 20,
    eng: ORMCollabEngine = Depends(_engine),
) -> Any:
    return {"results": eng.search_messages(query, channel_id, limit)}


# --- Presence ---


@router.post("/presence")
def update_presence(
    req: PresenceRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabEngine = Depends(_engine),
) -> Any:
    return eng.update_presence(user_id, req.status)


@router.get("/presence")
def get_presence(user_id: str | None = None, eng: ORMCollabEngine = Depends(_engine)) -> Any:
    # One handler serves both forms of GET /presence. A second, identically
    # routed ``GET /presence`` (the list form) previously sat below this one
    # and was permanently shadowed — FastAPI matches on path + method only, so
    # it could never be reached. Merging them recovers the list form (no
    # ``user_id`` given) and keeps the single-user lookup (``user_id`` given).
    if user_id is None:
        return {"presence": eng.list_presence()}
    presence = eng.get_presence(user_id)
    if presence is None:
        # Presence is not a resource whose absence is an error: a user with no
        # stored record is simply offline. Report the default (matching the
        # update_presence shape) with 200 rather than 404.
        return {"user_id": user_id, "status": "offline", "last_seen": None}
    return presence


# --- Typing ---


@router.post("/channels/{channel_id}/typing")
def set_typing(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabEngine = Depends(_engine),
) -> Any:
    return eng.set_typing(channel_id, user_id)


@router.delete("/channels/{channel_id}/typing")
def clear_typing(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabEngine = Depends(_engine),
) -> Any:
    return eng.clear_typing(channel_id, user_id)


@router.get("/channels/{channel_id}/typing")
def get_typing(channel_id: str, eng: ORMCollabEngine = Depends(_engine)) -> Any:
    return eng.get_typing(channel_id)


# --- Notification Preferences ---


@router.post("/notifications/prefs")
def set_notification_pref(
    req: NotifPrefRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabEngine = Depends(_engine),
) -> Any:
    return eng.set_notification_pref(user_id, req.channel_id, req.level, req.muted_until)


@router.get("/notifications/prefs/{channel_id}")
def get_notification_pref(
    channel_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabEngine = Depends(_engine),
) -> Any:
    return eng.get_notification_pref(user_id, channel_id)


@router.get("/notifications/prefs")
def list_notification_prefs(
    user_id: str = Depends(get_current_user_id),
    eng: ORMCollabEngine = Depends(_engine),
) -> Any:
    return {"prefs": eng.list_notification_prefs(user_id)}
