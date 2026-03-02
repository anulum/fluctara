# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for Social & Community (Phase 22)."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fluctara.community.engine import (
    ChallengeType,
    CommunityManager,
    ProtocolVisibility,
    SessionMode,
)

router = APIRouter(prefix="/api/v1/community", tags=["community"])

_engine: CommunityManager | None = None


def _lazy() -> CommunityManager:
    global _engine
    if _engine is None:
        _engine = CommunityManager()
    return _engine


# --- Request models ---


class CreateProfileRequest(BaseModel):
    user_id: str
    display_name: str
    bio: str = ""
    avatar_url: str = ""
    specialties: list[str] = Field(default_factory=list)


class UpdateProfileRequest(BaseModel):
    bio: str | None = None
    avatar_url: str | None = None
    specialties: list[str] | None = None


class FollowRequest(BaseModel):
    follower_id: str
    target_id: str


class ShareProtocolRequest(BaseModel):
    creator_id: str
    creator_name: str
    name: str
    description: str = ""
    goal: str = "meditation"
    parameters: dict = Field(default_factory=dict)
    visibility: ProtocolVisibility = ProtocolVisibility.PUBLIC
    tags: list[str] = Field(default_factory=list)


class BrowseRequest(BaseModel):
    goal: str | None = None
    tags: list[str] | None = None
    sort_by: str = "downloads"
    limit: int = Field(20, ge=1, le=100)
    offset: int = Field(0, ge=0)


class RateRequest(BaseModel):
    rating: float = Field(..., ge=1.0, le=5.0)


class CreateSessionRequest(BaseModel):
    host_id: str
    host_name: str
    title: str
    description: str = ""
    mode: SessionMode = SessionMode.GUIDED
    protocol: dict = Field(default_factory=dict)
    max_participants: int = Field(10, ge=2, le=100)
    scheduled_time: str = ""


class JoinLeaveRequest(BaseModel):
    user_id: str


class SendMessageRequest(BaseModel):
    user_id: str
    user_name: str
    content: str


class CreateChallengeRequest(BaseModel):
    creator_id: str
    title: str
    description: str = ""
    challenge_type: ChallengeType = ChallengeType.STREAK
    goal_value: float = Field(7.0, gt=0)
    start_date: str = ""
    end_date: str = ""
    rewards: list[str] = Field(default_factory=list)


class JoinChallengeRequest(BaseModel):
    user_id: str


class UpdateProgressRequest(BaseModel):
    user_id: str
    value: float = Field(..., gt=0)


class AwardBadgeRequest(BaseModel):
    badge: str


# --- Profile endpoints ---


@router.post("/profiles")
def create_profile(req: CreateProfileRequest):
    return asdict(
        _lazy().create_profile(
            req.user_id,
            req.display_name,
            {"bio": req.bio, "avatar_url": req.avatar_url, "specialties": req.specialties},
        )
    )


@router.get("/profiles/{user_id}")
def get_profile(user_id: str):
    p = _lazy().get_profile(user_id)
    if not p:
        raise HTTPException(404, "Profile not found")
    return p


@router.patch("/profiles/{user_id}")
def update_profile(user_id: str, req: UpdateProfileRequest):
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    result = _lazy().update_profile(user_id, updates)
    if not result:
        raise HTTPException(404, "Profile not found")
    return result


@router.post("/profiles/follow")
def follow_user(req: FollowRequest):
    return _lazy().follow_user(req.follower_id, req.target_id)


@router.post("/profiles/unfollow")
def unfollow_user(req: FollowRequest):
    return _lazy().unfollow_user(req.follower_id, req.target_id)


@router.post("/profiles/{user_id}/badge")
def award_badge(user_id: str, req: AwardBadgeRequest):
    result = _lazy().award_badge(user_id, req.badge)
    if not result:
        raise HTTPException(404, "Profile not found")
    return result


@router.get("/experts")
def get_experts():
    return {"experts": _lazy().get_experts()}


# --- Marketplace endpoints ---


@router.post("/marketplace/share")
def share_protocol(req: ShareProtocolRequest):
    data = req.model_dump()
    creator_id = data.pop("creator_id")
    creator_name = data.pop("creator_name")
    return asdict(_lazy().marketplace.share_protocol(creator_id, creator_name, data))


@router.post("/marketplace/browse")
def browse_protocols(req: BrowseRequest):
    return {
        "protocols": _lazy().marketplace.browse_protocols(
            req.goal,
            req.tags,
            req.sort_by,
            req.limit,
            req.offset,
        )
    }


@router.get("/marketplace/{protocol_id}")
def get_protocol(protocol_id: str):
    p = _lazy().marketplace.get_protocol(protocol_id)
    if not p:
        raise HTTPException(404, "Protocol not found")
    return p


@router.post("/marketplace/{protocol_id}/download")
def download_protocol(protocol_id: str, user_id: str):
    result = _lazy().marketplace.download_protocol(protocol_id, user_id)
    if not result:
        raise HTTPException(404, "Protocol not found")
    return result


@router.post("/marketplace/{protocol_id}/like")
def like_protocol(protocol_id: str):
    result = _lazy().marketplace.like_protocol(protocol_id)
    if not result:
        raise HTTPException(404, "Protocol not found")
    return result


@router.post("/marketplace/{protocol_id}/rate")
def rate_protocol(protocol_id: str, req: RateRequest):
    result = _lazy().marketplace.rate_protocol(protocol_id, req.rating)
    if not result:
        raise HTTPException(404, "Protocol not found")
    return result


@router.get("/marketplace/user/{user_id}/library")
def get_user_library(user_id: str):
    return {"protocols": _lazy().marketplace.get_user_library(user_id)}


# --- Group session endpoints ---


@router.post("/sessions")
def create_session(req: CreateSessionRequest):
    data = req.model_dump()
    host_id = data.pop("host_id")
    host_name = data.pop("host_name")
    return asdict(_lazy().sessions.create_session(host_id, host_name, data))


@router.post("/sessions/{session_id}/join")
def join_session(session_id: str, req: JoinLeaveRequest):
    result = _lazy().sessions.join_session(session_id, req.user_id)
    if result is None:
        raise HTTPException(404, "Session not found or not joinable")
    return result


@router.post("/sessions/{session_id}/leave")
def leave_session(session_id: str, req: JoinLeaveRequest):
    result = _lazy().sessions.leave_session(session_id, req.user_id)
    if not result:
        raise HTTPException(404, "Session not found")
    return result


@router.post("/sessions/{session_id}/start")
def start_session(session_id: str, host_id: str):
    result = _lazy().sessions.start_session(session_id, host_id)
    if not result:
        raise HTTPException(403, "Not host or session not found")
    return result


@router.post("/sessions/{session_id}/end")
def end_session(session_id: str, host_id: str):
    result = _lazy().sessions.end_session(session_id, host_id)
    if not result:
        raise HTTPException(403, "Not host or session not found")
    return result


@router.post("/sessions/{session_id}/messages")
def send_message(session_id: str, req: SendMessageRequest):
    result = _lazy().sessions.send_message(session_id, req.user_id, req.user_name, req.content)
    if not result:
        raise HTTPException(404, "Session not found")
    return result


@router.get("/sessions/{session_id}/messages")
def get_messages(session_id: str, limit: int = 50):
    return {"messages": _lazy().sessions.get_messages(session_id, limit)}


@router.get("/sessions/active")
def list_active_sessions():
    return {"sessions": _lazy().sessions.list_active_sessions()}


@router.get("/sessions/scheduled")
def list_scheduled_sessions():
    return {"sessions": _lazy().sessions.list_scheduled_sessions()}


# --- Challenge endpoints ---


@router.post("/challenges")
def create_challenge(req: CreateChallengeRequest):
    data = req.model_dump()
    creator_id = data.pop("creator_id")
    return asdict(_lazy().challenges.create_challenge(creator_id, data))


@router.post("/challenges/{challenge_id}/join")
def join_challenge(challenge_id: str, req: JoinChallengeRequest):
    result = _lazy().challenges.join_challenge(challenge_id, req.user_id)
    if not result:
        raise HTTPException(404, "Challenge not found")
    return result


@router.post("/challenges/{challenge_id}/progress")
def update_progress(challenge_id: str, req: UpdateProgressRequest):
    result = _lazy().challenges.update_progress(challenge_id, req.user_id, req.value)
    if not result:
        raise HTTPException(404, "Challenge or participant not found")
    return result


@router.get("/challenges/active")
def get_active_challenges():
    return {"challenges": _lazy().challenges.get_active_challenges()}


@router.get("/challenges/user/{user_id}")
def get_user_challenges(user_id: str):
    return {"challenges": _lazy().challenges.get_user_challenges(user_id)}
