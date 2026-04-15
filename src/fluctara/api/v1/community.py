# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Community
"""REST endpoints for Social & Community — ORM-backed."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.community.engine import (
    ChallengeType,
    ProtocolVisibility,
    SessionMode,
)
from fluctara.community.orm_engine import ORMCommunityEngine
from fluctara.db.deps import Session, get_db

router = APIRouter(prefix="/api/v1/community", tags=["community"])


def _engine(db: Session = Depends(get_db)) -> ORMCommunityEngine:
    return ORMCommunityEngine(db=db)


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
    parameters: dict[str, Any] = Field(default_factory=dict)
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
    protocol: dict[str, Any] = Field(default_factory=dict)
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
def create_profile(
    req: CreateProfileRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    return eng.create_profile(
        user_id,
        req.display_name,
        {
            "bio": req.bio,
            "avatar_url": req.avatar_url,
            "specialties": req.specialties,
        },
    )


@router.get("/profiles")
def get_profile(
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    p = eng.get_profile(user_id)
    if not p:
        raise HTTPException(404, "Profile not found")
    return p


@router.patch("/profiles")
def update_profile(
    req: UpdateProfileRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:

    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    result = eng.update_profile(user_id, updates)
    if not result:
        raise HTTPException(404, "Profile not found")
    return result


@router.patch("/profiles/{user_id}")
def update_profile_for_user(
    user_id: str,
    req: UpdateProfileRequest,
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    """Compatibility alias for explicit-user frontend paths."""
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    result = eng.update_profile(user_id, updates)
    if not result:
        raise HTTPException(404, "Profile not found")
    return result


@router.post("/profiles/follow")
def follow_user(
    req: FollowRequest,
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    return eng.follow_user(req.follower_id, req.target_id)


@router.post("/profiles/unfollow")
def unfollow_user(
    req: FollowRequest,
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    return eng.unfollow_user(req.follower_id, req.target_id)


@router.post("/profiles/badge")
def award_badge(
    req: AwardBadgeRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    result = eng.award_badge(user_id, req.badge)
    if not result:
        raise HTTPException(404, "Profile not found")
    return result


@router.get("/experts")
def get_experts(eng: ORMCommunityEngine = Depends(_engine)) -> Any:
    return {"experts": eng.get_experts()}


# --- Marketplace endpoints ---


@router.post("/marketplace/share")
def share_protocol(
    req: ShareProtocolRequest,
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    data = req.model_dump()
    creator_id = data.pop("creator_id")
    creator_name = data.pop("creator_name")
    return eng.share_protocol(creator_id, creator_name, data)


@router.post("/marketplace/browse")
def browse_protocols(
    req: BrowseRequest,
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    return {
        "protocols": eng.browse_protocols(req.goal, req.tags, req.sort_by, req.limit, req.offset)
    }


@router.get("/marketplace/{protocol_id}")
def get_protocol(
    protocol_id: str,
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    p = eng.get_shared_protocol(protocol_id)
    if not p:
        raise HTTPException(404, "Protocol not found")
    return p


@router.post("/marketplace/{protocol_id}/download")
def download_protocol(
    protocol_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    result = eng.download_protocol(protocol_id, user_id)
    if not result:
        raise HTTPException(404, "Protocol not found")
    return result


@router.post("/marketplace/{protocol_id}/like")
def like_protocol(
    protocol_id: str,
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    result = eng.like_protocol(protocol_id)
    if not result:
        raise HTTPException(404, "Protocol not found")
    return result


@router.post("/marketplace/{protocol_id}/rate")
def rate_protocol(
    protocol_id: str,
    req: RateRequest,
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    result = eng.rate_protocol(protocol_id, req.rating)
    if not result:
        raise HTTPException(404, "Protocol not found")
    return result


@router.get("/marketplace/user/library")
def get_user_library(
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    return {"protocols": eng.get_user_library(user_id)}


# --- Group session endpoints ---


@router.post("/sessions")
def create_session(
    req: CreateSessionRequest,
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    data = req.model_dump()
    host_id = data.pop("host_id")
    host_name = data.pop("host_name")
    return eng.create_group_session(host_id, host_name, data)


@router.post("/sessions/{session_id}/join")
def join_session(
    session_id: str,
    req: JoinLeaveRequest,
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    result = eng.join_group_session(session_id, req.user_id)
    if result is None:
        raise HTTPException(404, "Session not found or not joinable")
    return result


@router.post("/sessions/{session_id}/leave")
def leave_session(
    session_id: str,
    req: JoinLeaveRequest,
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    result = eng.leave_group_session(session_id, req.user_id)
    if not result:
        raise HTTPException(404, "Session not found")
    return result


@router.post("/sessions/{session_id}/start")
def start_session(
    session_id: str,
    host_id: str,
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    result = eng.start_group_session(session_id, host_id)
    if not result:
        raise HTTPException(403, "Not host or session not found")
    return result


@router.post("/sessions/{session_id}/end")
def end_session(
    session_id: str,
    host_id: str,
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    result = eng.end_group_session(session_id, host_id)
    if not result:
        raise HTTPException(403, "Not host or session not found")
    return result


@router.post("/sessions/{session_id}/messages")
def send_message(
    session_id: str,
    req: SendMessageRequest,
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    result = eng.send_message(session_id, req.user_id, req.user_name, req.content)
    if not result:
        raise HTTPException(404, "Session not found")
    return result


@router.get("/sessions/{session_id}/messages")
def get_messages(
    session_id: str,
    limit: int = 50,
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    return {"messages": eng.get_messages(session_id, limit)}


@router.get("/sessions/active")
def list_active_sessions(
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    return {"sessions": eng.list_active_sessions()}


@router.get("/sessions/scheduled")
def list_scheduled_sessions(
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    return {"sessions": eng.list_scheduled_sessions()}


# --- Challenge endpoints ---


@router.post("/challenges")
def create_challenge(
    req: CreateChallengeRequest,
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    data = req.model_dump()
    creator_id = data.pop("creator_id")
    return eng.create_challenge(creator_id, data)


@router.post("/challenges/{challenge_id}/join")
def join_challenge(
    challenge_id: str,
    req: JoinChallengeRequest,
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    result = eng.join_challenge(challenge_id, req.user_id)
    if not result:
        raise HTTPException(404, "Challenge not found")
    return result


@router.post("/challenges/{challenge_id}/progress")
def update_progress(
    challenge_id: str,
    req: UpdateProgressRequest,
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    result = eng.update_progress(challenge_id, req.user_id, req.value)
    if not result:
        raise HTTPException(404, "Challenge or participant not found")
    return result


@router.get("/challenges/active")
def get_active_challenges(
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    return {"challenges": eng.get_active_challenges()}


@router.get("/challenges/user")
def get_user_challenges(
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityEngine = Depends(_engine),
) -> Any:
    return {"challenges": eng.get_user_challenges(user_id)}
