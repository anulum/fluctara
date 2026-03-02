# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for real-time collaboration."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from fluctara.collab.engine import CollabEngine

router = APIRouter(prefix="/api/v1/collab", tags=["collab"])

_engine: CollabEngine | None = None


def _lazy() -> CollabEngine:
    global _engine
    if _engine is None:
        _engine = CollabEngine()
    return _engine


class ChannelRequest(BaseModel):
    name: str
    channel_type: str = "public"
    created_by: str = ""
    topic: str = ""


class MessageRequest(BaseModel):
    channel_id: str
    sender_id: str
    content: str
    thread_id: str | None = None


class EditMessageRequest(BaseModel):
    content: str


class ReactionRequest(BaseModel):
    user_id: str
    emoji: str


class PresenceRequest(BaseModel):
    user_id: str
    status: str = "online"


class TypingRequest(BaseModel):
    user_id: str


class NotifPrefRequest(BaseModel):
    user_id: str
    channel_id: str
    level: str = "all"
    muted_until: str | None = None


# --- Channels ---


@router.post("/channels")
def create_channel(req: ChannelRequest):
    ch = _lazy().create_channel(req.name, req.channel_type, req.created_by, req.topic)
    return asdict(ch)


@router.get("/channels")
def list_channels(user_id: str | None = None):
    return {"channels": _lazy().list_channels(user_id)}


@router.get("/channels/{channel_id}")
def get_channel(channel_id: str):
    ch = _lazy().get_channel(channel_id)
    if not ch:
        raise HTTPException(404, "Channel not found")
    return ch


@router.post("/channels/{channel_id}/join")
def join_channel(channel_id: str, user_id: str):
    ch = _lazy().join_channel(channel_id, user_id)
    if not ch:
        raise HTTPException(404, "Channel not found")
    return ch


@router.post("/channels/{channel_id}/leave")
def leave_channel(channel_id: str, user_id: str):
    ch = _lazy().leave_channel(channel_id, user_id)
    if not ch:
        raise HTTPException(404, "Channel not found")
    return ch


@router.post("/channels/{channel_id}/archive")
def archive_channel(channel_id: str):
    ch = _lazy().archive_channel(channel_id)
    if not ch:
        raise HTTPException(404, "Channel not found")
    return ch


@router.patch("/channels/{channel_id}/topic")
def set_topic(channel_id: str, topic: str):
    ch = _lazy().set_topic(channel_id, topic)
    if not ch:
        raise HTTPException(404, "Channel not found")
    return ch


# --- Messages ---


@router.post("/messages")
def send_message(req: MessageRequest):
    msg = _lazy().send_message(req.channel_id, req.sender_id, req.content, req.thread_id)
    if not msg:
        raise HTTPException(404, "Channel not found")
    return asdict(msg)


@router.patch("/messages/{message_id}")
def edit_message(message_id: str, req: EditMessageRequest):
    msg = _lazy().edit_message(message_id, req.content)
    if not msg:
        raise HTTPException(404, "Message not found")
    return msg


@router.delete("/messages/{message_id}")
def delete_message(message_id: str):
    if not _lazy().delete_message(message_id):
        raise HTTPException(404, "Message not found")
    return {"deleted": True}


@router.get("/channels/{channel_id}/messages")
def get_messages(channel_id: str, limit: int = 50, thread_id: str | None = None):
    return {"messages": _lazy().get_messages(channel_id, limit, thread_id)}


@router.post("/messages/{message_id}/reactions")
def add_reaction(message_id: str, req: ReactionRequest):
    msg = _lazy().add_reaction(message_id, req.user_id, req.emoji)
    if not msg:
        raise HTTPException(404, "Message not found")
    return msg


@router.delete("/messages/{message_id}/reactions")
def remove_reaction(message_id: str, user_id: str, emoji: str):
    msg = _lazy().remove_reaction(message_id, user_id, emoji)
    if not msg:
        raise HTTPException(404, "Message not found")
    return msg


@router.post("/messages/{message_id}/pin")
def pin_message(message_id: str):
    msg = _lazy().pin_message(message_id)
    if not msg:
        raise HTTPException(404, "Message not found")
    return msg


@router.post("/messages/{message_id}/unpin")
def unpin_message(message_id: str):
    msg = _lazy().unpin_message(message_id)
    if not msg:
        raise HTTPException(404, "Message not found")
    return msg


@router.get("/search")
def search_messages(query: str, channel_id: str | None = None, limit: int = 20):
    return {"results": _lazy().search_messages(query, channel_id, limit)}


# --- Presence ---


@router.post("/presence")
def update_presence(req: PresenceRequest):
    p = _lazy().update_presence(req.user_id, req.status)
    return asdict(p)


@router.get("/presence/{user_id}")
def get_presence(user_id: str):
    p = _lazy().get_presence(user_id)
    if not p:
        raise HTTPException(404, "User not found")
    return p


@router.get("/presence")
def list_presence():
    return {"presence": _lazy().list_presence()}


# --- Typing ---


@router.post("/channels/{channel_id}/typing")
def set_typing(channel_id: str, req: TypingRequest):
    return _lazy().set_typing(channel_id, req.user_id)


@router.delete("/channels/{channel_id}/typing")
def clear_typing(channel_id: str, user_id: str):
    return _lazy().clear_typing(channel_id, user_id)


@router.get("/channels/{channel_id}/typing")
def get_typing(channel_id: str):
    return _lazy().get_typing(channel_id)


# --- Notification Preferences ---


@router.post("/notifications/prefs")
def set_notification_pref(req: NotifPrefRequest):
    p = _lazy().set_notification_pref(req.user_id, req.channel_id, req.level, req.muted_until)
    return asdict(p)


@router.get("/notifications/prefs/{user_id}/{channel_id}")
def get_notification_pref(user_id: str, channel_id: str):
    return _lazy().get_notification_pref(user_id, channel_id)


@router.get("/notifications/prefs/{user_id}")
def list_notification_prefs(user_id: str):
    return {"prefs": _lazy().list_notification_prefs(user_id)}
