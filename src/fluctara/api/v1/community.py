# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Community
"""REST endpoints for Social & Community — ORM-backed.

**Authorisation.** Profiles, follows and the user's protocol library are scoped
to the authenticated caller. Group-session **transcripts are participant-private**:
only an account that has joined a session may read its messages or post to it, so
one caller cannot read or inject into another circle's chat — a non-member is
refused exactly as if the session id did not exist (no existence oracle).
Previously the read route bound no caller identity and neither route checked
membership, so any authenticated user could read another circle's whole
transcript by id and inject messages into it. Shared protocols, the expert
directory and the active/scheduled session lists are public discovery views by
design; the host-only ``start``/``end`` controls are enforced in the engine.
A shared protocol is listed, read, downloaded, liked or rated only where its
visibility allows (public and community: every signed-in account; private: its
creator; friends: its creator and the accounts that are the creator's friends in
``/api/v1/gamification/friends`` — both asked — at the time of the request); any
other is answered as not found (since 2026-11-22; before, the visibility was stored
and ignored).

**Badges** are awarded and removed by an operator only (``FLUCTARA_OPERATOR_USERS``),
to or from the profile of a user named by id; awarding a badge the profile holds, or
removing one it does not hold, changes nothing (since 2026-11-24; before, any caller
awarded any string to their own profile, again on every call). Badges stored before
then stay until an operator removes them.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator

from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.community.orm_store import ORMCommunityStore
from fluctara.community.suite import (
    ChallengeType,
    ProtocolVisibility,
    SessionMode,
)
from fluctara.db.deps import Session, get_db

router = APIRouter(prefix="/api/v1/community", tags=["community"])


def _engine(db: Session = Depends(get_db)) -> ORMCommunityStore:
    return ORMCommunityStore(db=db)


# --- Request models ---


def _reject_bool(value: Any) -> Any:
    if isinstance(value, bool):
        raise ValueError("Value must be a finite number")
    return value


class CreateProfileRequest(BaseModel):
    """Request payload for creating or replacing the caller's community profile."""

    display_name: str
    bio: str = ""
    avatar_url: str = ""
    specialties: list[str] = Field(default_factory=list)


class UpdateProfileRequest(BaseModel):
    """Partial update payload for the caller's community profile fields."""

    bio: str | None = None
    avatar_url: str | None = None
    specialties: list[str] | None = None


class FollowRequest(BaseModel):
    """Request payload naming a target account to follow or unfollow."""

    target_id: str


class ShareProtocolRequest(BaseModel):
    """Request payload for publishing a protocol to the community marketplace."""

    creator_name: str
    name: str
    description: str = ""
    goal: str = "meditation"
    parameters: dict[str, Any] = Field(default_factory=dict)
    visibility: ProtocolVisibility = ProtocolVisibility.PUBLIC
    tags: list[str] = Field(default_factory=list)


class BrowseRequest(BaseModel):
    """Filter, sort, and pagination parameters for browsing shared protocols."""

    goal: str | None = None
    tags: list[str] | None = None
    sort_by: Literal["downloads", "likes", "rating", "recent", "newest"] = "downloads"
    limit: int = Field(20, ge=1, le=100)
    offset: int = Field(0, ge=0)


class RateRequest(BaseModel):
    """Finite 1–5 star rating submitted for a visible shared protocol."""

    model_config = ConfigDict(allow_inf_nan=False)
    rating: float = Field(..., ge=1.0, le=5.0)

    @field_validator("rating", mode="before")
    @classmethod
    def _no_bool_rating(cls, value: Any) -> Any:
        return _reject_bool(value)


class CreateSessionRequest(BaseModel):
    """Request payload for creating a hosted group entrainment session."""

    host_name: str
    title: str
    description: str = ""
    mode: SessionMode = SessionMode.GUIDED
    protocol: dict[str, Any] = Field(default_factory=dict)
    max_participants: int = Field(10, ge=2, le=100)
    scheduled_time: str = ""


class SendMessageRequest(BaseModel):
    """Chat message payload posted by a group-session participant."""

    user_name: str
    content: str


class CreateChallengeRequest(BaseModel):
    """Request payload for creating a community practice challenge."""

    model_config = ConfigDict(allow_inf_nan=False)
    title: str
    description: str = ""
    challenge_type: ChallengeType = ChallengeType.STREAK
    goal_value: float = Field(7.0, gt=0)
    start_date: str = ""
    end_date: str = ""
    rewards: list[str] = Field(default_factory=list)

    @field_validator("goal_value", mode="before")
    @classmethod
    def _no_bool_goal_value(cls, value: Any) -> Any:
        return _reject_bool(value)


class UpdateProgressRequest(BaseModel):
    """Positive finite progress increment submitted by a challenge participant."""

    model_config = ConfigDict(allow_inf_nan=False)
    value: float = Field(..., gt=0)

    @field_validator("value", mode="before")
    @classmethod
    def _no_bool_value(cls, value: Any) -> Any:
        return _reject_bool(value)


_BADGE_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"
_USER_ID_MAX = 200
# Badges stored before awarding became operator-only can be any text; removal takes them
# as stored, so its bound is wide.
_STORED_BADGE_MAX = 4096


class AwardBadgeRequest(BaseModel):
    """An operator's award of one badge to the community profile of ``user_id``.

    ``badge`` is an identifier: 1–64 letters, digits, ``_`` or ``-``, starting with a
    letter or a digit.
    """

    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(..., min_length=1, max_length=_USER_ID_MAX, pattern=r"\S")
    badge: str = Field(..., pattern=_BADGE_PATTERN)


# --- Profile endpoints ---


@router.post("/profiles")
def create_profile(
    req: CreateProfileRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """Create or replace the authenticated caller's community profile."""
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
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """Return the authenticated caller's community profile, or 404 when absent."""
    p = eng.get_profile(user_id)
    if not p:
        raise HTTPException(404, "Profile not found")
    return p


@router.patch("/profiles")
def update_profile(
    req: UpdateProfileRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """Update non-null fields on the caller's community profile, or 404 when absent."""
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    result = eng.update_profile(user_id, updates)
    if not result:
        raise HTTPException(404, "Profile not found")
    return result


@router.post("/profiles/follow")
def follow_user(
    req: FollowRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """Record that the authenticated caller follows the requested target account."""
    return eng.follow_user(user_id, req.target_id)


@router.post("/profiles/unfollow")
def unfollow_user(
    req: FollowRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """Remove the caller's follow link to the requested target account."""
    return eng.unfollow_user(user_id, req.target_id)


@router.post("/profiles/badge")
def award_badge(
    req: AwardBadgeRequest,
    _operator: str = Depends(require_operator),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """Award a badge to ``user_id``'s profile (operator only); 404 when it has none.

    Awarding a badge the profile already holds changes nothing.
    """
    result = eng.award_badge(req.user_id, req.badge)
    if not result:
        raise HTTPException(404, "Profile not found")
    return result


@router.delete("/profiles/badge")
def remove_badge(
    user_id: str = Query(..., min_length=1, max_length=_USER_ID_MAX, pattern=r"\S"),
    badge: str = Query(..., max_length=_STORED_BADGE_MAX),
    _operator: str = Depends(require_operator),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """Remove a badge from ``user_id``'s profile (operator only); 404 when it has none.

    Every stored copy of the badge goes; removing one the profile does not hold
    changes nothing. ``badge`` is matched as stored, so a badge saved before awarding
    became operator-only can be removed whatever its text, the empty string included;
    only an absent ``badge`` parameter is refused.
    """
    result = eng.remove_badge(user_id, badge)
    if not result:
        raise HTTPException(404, "Profile not found")
    return result


@router.get("/experts")
def get_experts(eng: ORMCommunityStore = Depends(_engine)) -> Any:
    """List all community profiles that declare at least one specialty."""
    return {"experts": eng.get_experts()}


# --- Marketplace endpoints ---


@router.post("/marketplace/share")
def share_protocol(
    req: ShareProtocolRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """Publish a shared protocol owned by the authenticated caller."""
    data = req.model_dump()
    creator_name = data.pop("creator_name")
    return eng.share_protocol(user_id, creator_name, data)


@router.post("/marketplace/browse")
def browse_protocols(
    req: BrowseRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """List shared protocols visible to the caller, filtered, sorted, and paged."""
    return {
        "protocols": eng.browse_protocols(
            req.goal, req.tags, req.sort_by, req.limit, req.offset, viewer=user_id
        )
    }


@router.get("/marketplace/{protocol_id}")
def get_protocol(
    protocol_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """Return a shared protocol the caller may see; 404 when absent or not visible."""
    p = eng.get_shared_protocol(protocol_id, viewer=user_id)
    if not p:
        raise HTTPException(404, "Protocol not found")
    return p


@router.post("/marketplace/{protocol_id}/download")
def download_protocol(
    protocol_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """Increment the download count of a visible shared protocol, or 404."""
    result = eng.download_protocol(protocol_id, user_id)
    if not result:
        raise HTTPException(404, "Protocol not found")
    return result


@router.post("/marketplace/{protocol_id}/like")
def like_protocol(
    protocol_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """Like a shared protocol the caller may see, once per account; 404 when absent or hidden."""
    result = eng.like_protocol(protocol_id, viewer=user_id)
    if not result:
        raise HTTPException(404, "Protocol not found")
    return result


@router.post("/marketplace/{protocol_id}/rate")
def rate_protocol(
    protocol_id: str,
    req: RateRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """Rate a shared protocol the caller may see, 1–5; 404 when absent or not visible.

    One rating per account: a repeated rating replaces the caller's earlier one.
    """
    result = eng.rate_protocol(protocol_id, req.rating, viewer=user_id)
    if not result:
        raise HTTPException(404, "Protocol not found")
    return result


@router.get("/marketplace/user/library")
def get_user_library(
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """List all protocols shared by the authenticated caller."""
    return {"protocols": eng.get_user_library(user_id)}


# --- Group session endpoints ---


@router.post("/sessions")
def create_session(
    req: CreateSessionRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """Create a group entrainment session hosted by the authenticated caller."""
    data = req.model_dump()
    host_name = data.pop("host_name")
    return eng.create_group_session(user_id, host_name, data)


@router.post("/sessions/{session_id}/join")
def join_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """Add the caller to a waiting or scheduled group session, or 404 when closed/full."""
    result = eng.join_group_session(session_id, user_id)
    if result is None:
        raise HTTPException(404, "Session not found or not joinable")
    return result


@router.post("/sessions/{session_id}/leave")
def leave_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """Remove the caller from a group session roster, or 404 when absent."""
    result = eng.leave_group_session(session_id, user_id)
    if not result:
        raise HTTPException(404, "Session not found")
    return result


@router.post("/sessions/{session_id}/start")
def start_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """Start an open group session as host. Missing, ended or unowned sessions return 403."""
    result = eng.start_group_session(session_id, user_id)
    if not result:
        raise HTTPException(403, "Only the host can start an open session.")
    return result


@router.post("/sessions/{session_id}/end")
def end_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """End a hosted group session, preserving the first end time on retries."""
    result = eng.end_group_session(session_id, user_id)
    if not result:
        raise HTTPException(403, "Not host or session not found")
    return result


@router.post("/sessions/{session_id}/messages")
def send_message(
    session_id: str,
    req: SendMessageRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """Post as a participant. Missing, ended and unjoined sessions return 404."""
    result = eng.send_message(session_id, user_id, req.user_name, req.content)
    if not result:
        raise HTTPException(404, "Session not found")
    return result


@router.get("/sessions/{session_id}/messages")
def get_messages(
    session_id: str,
    limit: int = Query(50, ge=1, le=200),
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """Return up to ``limit`` (1–200) recent messages for a joined session participant."""
    return {"messages": eng.get_messages(session_id, user_id, limit)}


@router.get("/sessions/active")
def list_active_sessions(
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """List all currently active group sessions."""
    return {"sessions": eng.list_active_sessions()}


@router.get("/sessions/scheduled")
def list_scheduled_sessions(
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """List all waiting or scheduled group sessions."""
    return {"sessions": eng.list_scheduled_sessions()}


# --- Challenge endpoints ---


@router.post("/challenges")
def create_challenge(
    req: CreateChallengeRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """Create a community challenge owned by the authenticated caller."""
    data = req.model_dump()
    return eng.create_challenge(user_id, data)


@router.post("/challenges/{challenge_id}/join")
def join_challenge(
    challenge_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """Enrol the caller in an existing challenge, or 404 when absent."""
    result = eng.join_challenge(challenge_id, user_id)
    if not result:
        raise HTTPException(404, "Challenge not found")
    return result


@router.post("/challenges/{challenge_id}/progress")
def update_progress(
    challenge_id: str,
    req: UpdateProgressRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """Add positive finite progress for an enrolled participant, or 404."""
    result = eng.update_progress(challenge_id, user_id, req.value)
    if not result:
        raise HTTPException(404, "Challenge or participant not found")
    return result


@router.get("/challenges/active")
def get_active_challenges(
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """List all currently active community challenges."""
    return {"challenges": eng.get_active_challenges()}


@router.get("/challenges/user")
def get_user_challenges(
    user_id: str = Depends(get_current_user_id),
    eng: ORMCommunityStore = Depends(_engine),
) -> Any:
    """List all community challenges the authenticated caller has joined."""
    return {"challenges": eng.get_user_challenges(user_id)}
