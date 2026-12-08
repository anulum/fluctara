# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Phase 22 Social & Community Standalone Compatibility (Batch E Phase 3)
"""Standalone-compatible /api/v3/community/* routes.

Mirrors the contract surface of CCW Standalone Phase 22 social &
community module — user profiles, follow graph, expert directory,
protocol marketplace (share/browse/download/like/rate), group
sessions (create/join/leave/start/end + chat), and community
challenges (CRUD + join + progress).

**Names and identifiers.** A person appears under the display name on their community
profile, taken from the server, never from the request: the routes still accept the
standalone client's ``user_name`` / ``creator_name`` / ``host_name`` fields but ignore
them, so nobody can post, share or host under another person's name. Someone without a
profile appears as :data:`ANONYMOUS_NAME`. **No surface publishes an account identifier:**
challenge leaderboards carried every participant's account id with their progress to any
signed-in caller and now carry display names with ``is_you``; ``/challenges/user/{id}``
ignores the path id and answers for the caller, so nobody can ask which challenges another
account joined. ``/status`` counts across the whole platform, so it is operator-only.

**Caveats (lead first):**
- Closed-form stub only — there is NO real social graph backend,
  NO content moderation, NO marketplace search index, NO expert
  vetting, NO chat fan-out, NO challenge anti-cheat. All filtering
  and ranking is in-memory list comprehension.
- Challenge progress is whatever a participant reports; every view says so through
  ``progress_source``.
- All state is in-memory and process-local. Restart wipes profiles,
  followers, marketplace protocols, sessions, chat messages,
  challenges, and challenge progress.
- "Likes" are recorded as a set per protocol — once a user likes,
  the second like is a no-op (idempotent).
- Marketplace ratings are an arithmetic mean over all submissions —
  NO weighted averaging, NO outlier rejection.
- Group sessions support synchronous chat history but there is NO
  real-time delivery, NO presence, NO moderation tools.
- Challenge "leaderboard" is the participants' self-reported progress, highest first,
  under their display names.
- Tests verify SHAPE only — they do NOT verify privacy, moderation,
  ranking quality, or anti-abuse properties.
"""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from threading import RLock
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, Field, StrictFloat, StrictInt

from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.community.suite import protocol_visible_to

router = APIRouter(prefix="/api/v3/community", tags=["community"])

ANONYMOUS_NAME = "Member"
"""How a participant without a community profile is named."""

MAX_CHAT_MESSAGES = 1000
"""Most chat messages kept per group session; the oldest are dropped."""

MAX_CHALLENGE_PROGRESS = 1_000_000
"""Largest self-reported challenge progress accepted."""

PROGRESS_SOURCE = "self_reported"
"""Where challenge progress comes from."""


# -----------------------------------------------------------------------------
# Enums
# -----------------------------------------------------------------------------


class ProtocolVisibility(StrEnum):
    """Audience visibility for a shared community protocol."""

    PRIVATE = "private"
    COMMUNITY = "community"
    PUBLIC = "public"


class SessionMode(StrEnum):
    """Coordination mode of a process-memory community group session."""

    SYNCHRONIZED = "synchronized"
    INDEPENDENT = "independent"
    GUIDED = "guided"


class ChallengeType(StrEnum):
    """Scope category of a process-memory community challenge."""

    INDIVIDUAL = "individual"
    TEAM = "team"
    COMMUNITY = "community"


class CommunityRole(StrEnum):
    """Role label assigned on a community profile."""

    MEMBER = "member"
    EXPERT = "expert"
    MODERATOR = "moderator"


# -----------------------------------------------------------------------------
# In-memory state
# -----------------------------------------------------------------------------

_LOCK = RLock()
_profiles: dict[str, dict[str, Any]] = {}
_protocols: dict[str, dict[str, Any]] = {}
_protocol_likes: dict[str, set[str]] = {}
_protocol_ratings: dict[str, dict[str, float]] = {}
_user_libraries: dict[str, list[str]] = {}
_sessions: dict[str, dict[str, Any]] = {}
_session_chat: dict[str, list[dict[str, Any]]] = {}
_challenges: dict[str, dict[str, Any]] = {}


def _now() -> datetime:
    return datetime.now(UTC)


def _now_iso() -> str:
    return _now().isoformat()


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------


def _new_protocol_id() -> str:
    return f"proto_{uuid.uuid4().hex[:12]}"


def _new_session_id() -> str:
    return f"sess_{uuid.uuid4().hex[:12]}"


def _new_challenge_id() -> str:
    return f"chal_{uuid.uuid4().hex[:12]}"


def _new_message_id() -> str:
    return f"msg_{uuid.uuid4().hex[:12]}"


def _profile_view(profile: dict[str, Any]) -> dict[str, Any]:
    return {
        "user_id": profile["user_id"],
        "display_name": profile["display_name"],
        "role": profile["role"],
        "joined_date": profile["joined_date"],
        "bio": profile["bio"],
        "avatar_url": profile["avatar_url"],
        "specialties": profile["specialties"],
        "total_sessions": profile["total_sessions"],
        "protocols_shared": profile["protocols_shared"],
        "followers": len(profile["followers"]),
        "following": len(profile["following"]),
        "badges": profile["badges"],
        "verified": profile["verified"],
    }


def _protocol_view(protocol: dict[str, Any]) -> dict[str, Any]:
    return {
        "protocol_id": protocol["protocol_id"],
        "creator_id": protocol["creator_id"],
        "creator_name": protocol["creator_name"],
        "name": protocol["name"],
        "description": protocol["description"],
        "goal": protocol["goal"],
        "parameters": protocol["parameters"],
        "visibility": protocol["visibility"],
        "created_at": protocol["created_at"],
        "downloads": protocol["downloads"],
        "likes": protocol["likes"],
        "rating": round(float(protocol["rating"]), 2),
        "rating_count": protocol["rating_count"],
        "tags": protocol["tags"],
    }


def _session_view(session: dict[str, Any]) -> dict[str, Any]:
    return {
        "session_id": session["session_id"],
        "host_id": session["host_id"],
        "host_name": session["host_name"],
        "title": session["title"],
        "description": session["description"],
        "mode": session["mode"],
        "protocol": session["protocol"],
        "max_participants": session["max_participants"],
        "participant_count": len(session["participants"]),
        "status": session["status"],
        "scheduled_time": session["scheduled_time"],
        "started_at": session["started_at"],
        "chat_enabled": session["chat_enabled"],
        "video_enabled": session["video_enabled"],
    }


def _display_name(user_id: str) -> str:
    """Return the account's community display name, or :data:`ANONYMOUS_NAME`."""
    profile = _profiles.get(user_id)
    return str(profile["display_name"]) if profile else ANONYMOUS_NAME


def _challenge_view(challenge: dict[str, Any], caller_id: str) -> dict[str, Any]:
    """Return one challenge as ``caller_id`` sees it.

    The leaderboard carries display names and never an account identifier; the caller's
    own row is flagged, so a client can highlight it without being told who the others are.
    """
    rows = sorted(
        (
            {
                "display_name": _display_name(uid),
                "progress": prog,
                "is_you": uid == caller_id,
            }
            for uid, prog in challenge["participants"].items()
        ),
        key=lambda row: (-float(row["progress"]), str(row["display_name"])),
    )
    return {
        "challenge_id": challenge["challenge_id"],
        "creator_name": _display_name(challenge["creator_id"]),
        "title": challenge["title"],
        "description": challenge["description"],
        "challenge_type": challenge["challenge_type"],
        "goal_value": challenge["goal_value"],
        "start_date": challenge["start_date"],
        "end_date": challenge["end_date"],
        "participant_count": len(challenge["participants"]),
        "rewards": challenge["rewards"],
        "joined": caller_id in challenge["participants"],
        "your_progress": challenge["participants"].get(caller_id),
        "progress_source": PROGRESS_SOURCE,
        "leaderboard": rows,
    }


def _require_profile(user_id: str) -> dict[str, Any]:
    profile = _profiles.get(user_id)
    if profile is None:
        raise HTTPException(404, "Profile not found")
    return profile


def _require_protocol(protocol_id: str, viewer: str) -> dict[str, Any]:
    """Return the protocol when ``viewer`` may see it; 404 when absent or hidden alike."""
    protocol = _protocols.get(protocol_id)
    if protocol is None or not protocol_visible_to(protocol, viewer):
        raise HTTPException(404, "Protocol not found")
    return protocol


def _require_session(session_id: str) -> dict[str, Any]:
    session = _sessions.get(session_id)
    if session is None:
        raise HTTPException(404, "Session not found")
    return session


def _require_challenge(challenge_id: str) -> dict[str, Any]:
    challenge = _challenges.get(challenge_id)
    if challenge is None:
        raise HTTPException(404, "Challenge not found")
    return challenge


def _parse_visibility(value: str) -> ProtocolVisibility:
    """Return the visibility named by ``value``; an unknown one (``friends`` too) is private.

    It used to fall back to community, so a share asked for a narrower audience than this
    surface knows went to every signed-in account.
    """
    try:
        return ProtocolVisibility(value)
    except ValueError:
        return ProtocolVisibility.PRIVATE


def _parse_session_mode(value: str) -> SessionMode:
    try:
        return SessionMode(value)
    except ValueError:
        return SessionMode.SYNCHRONIZED


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


Specialty = Annotated[str, Field(min_length=1, max_length=64)]
"""One declared specialty on a community profile."""


class ProfileCreateRequest(BaseModel):
    """A community profile the caller creates for itself."""

    display_name: str = Field(..., min_length=1, max_length=50)
    bio: str | None = Field("", max_length=1000)
    specialties: Annotated[list[Specialty], Field(max_length=16)] | None = None


class ProfileUpdateRequest(BaseModel):
    """Fields of the caller's own profile to change."""

    display_name: str | None = Field(None, min_length=1, max_length=50)
    bio: str | None = Field(None, max_length=1000)
    avatar_url: str | None = Field(None, max_length=500)
    specialties: Annotated[list[Specialty], Field(max_length=16)] | None = None


class ShareProtocolRequest(BaseModel):
    """A protocol shared to the marketplace; the creator is the caller."""

    creator_name: str = Field("", max_length=100)
    """Accepted for contract parity and ignored: the name comes from the caller's profile."""
    name: str = Field(..., min_length=1, max_length=100)
    description: str = Field(..., min_length=10, max_length=500)
    goal: str
    parameters: dict[str, Any]
    visibility: str | None = "community"
    tags: list[str] | None = None


class RateProtocolRequest(BaseModel):
    """A 1–5 rating of a shared protocol; a JSON boolean is refused, not read as 1 or 0."""

    rating: StrictFloat | StrictInt = Field(..., ge=1, le=5)
    review: str | None = None


class CreateSessionRequest(BaseModel):
    """A group session the caller hosts."""

    host_name: str = Field("", max_length=100)
    """Accepted for contract parity and ignored: the host name comes from the profile."""
    title: str = Field(..., min_length=1, max_length=100)
    description: str = Field("", max_length=500)
    mode: str = "synchronized"
    protocol: dict[str, Any]
    max_participants: int = Field(50, ge=2, le=500)
    scheduled_time: str | None = None
    chat_enabled: bool = True
    video_enabled: bool = False


class JoinSessionRequest(BaseModel):
    """Join a group session; the participant name comes from the caller's profile."""

    user_name: str = Field("", max_length=100)
    """Accepted for contract parity and ignored."""


class ChatMessageRequest(BaseModel):
    """One chat message in a group session the caller has joined."""

    user_name: str = Field("", max_length=100)
    """Accepted for contract parity and ignored: the sender name comes from the profile."""

    content: str = Field(..., min_length=1, max_length=500)


class CreateChallengeRequest(BaseModel):
    """Parameters for creating a process-memory community challenge."""

    title: str = Field(..., min_length=1, max_length=100)
    description: str = Field("", max_length=500)
    challenge_type: str
    goal_value: int = Field(..., gt=0)
    duration_days: int = Field(..., ge=1, le=90)
    rewards: list[str] | None = None


# -----------------------------------------------------------------------------
# Profile routes
# -----------------------------------------------------------------------------


@router.post("/profile")
def create_profile(
    request: ProfileCreateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Create a process-memory community profile for the authenticated caller."""
    with _LOCK:
        if user_id in _profiles:
            raise HTTPException(400, "Profile already exists")
        profile: dict[str, Any] = {
            "user_id": user_id,
            "display_name": request.display_name,
            "role": CommunityRole.MEMBER.value,
            "joined_date": _now_iso(),
            "bio": request.bio or "",
            "avatar_url": None,
            "specialties": list(request.specialties or []),
            "total_sessions": 0,
            "protocols_shared": 0,
            "followers": set(),
            "following": set(),
            "badges": [],
            "verified": False,
        }
        _profiles[user_id] = profile
        view = _profile_view(profile)
    return {"status": "created", "profile": view}


@router.get("/profile/{user_id}")
def get_profile(user_id: str) -> dict[str, Any]:
    """Return a public process-memory community profile by account identifier."""
    # Community profiles are public by design — any caller may view one.
    with _LOCK:
        profile = _require_profile(user_id)
        return _profile_view(profile)


@router.put("/profile/{path_user_id}")
def update_profile(
    path_user_id: str,
    request: ProfileUpdateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Update mutable fields on the authenticated caller's community profile."""
    # A profile can only be edited by its owner (the token user).
    del path_user_id
    with _LOCK:
        profile = _require_profile(user_id)
        if request.display_name is not None:
            profile["display_name"] = request.display_name
        if request.bio is not None:
            profile["bio"] = request.bio
        if request.avatar_url is not None:
            profile["avatar_url"] = request.avatar_url
        if request.specialties is not None:
            profile["specialties"] = list(request.specialties)
            if profile["specialties"]:
                profile["role"] = CommunityRole.EXPERT.value
        view = _profile_view(profile)
    return {"status": "updated", "profile": view}


@router.post("/profile/{path_user_id}/follow/{target_id}")
def follow_user(
    path_user_id: str,
    target_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record the authenticated caller following ``target_id`` in process memory."""
    # The follower is the token user; target_id is the followed party (a reference).
    del path_user_id
    with _LOCK:
        if target_id not in _profiles:
            raise HTTPException(404, "Target user not found")
        if user_id == target_id:
            raise HTTPException(400, "Cannot follow yourself")
        actor = _profiles.setdefault(
            user_id,
            {
                "user_id": user_id,
                "display_name": user_id,
                "role": CommunityRole.MEMBER.value,
                "joined_date": _now_iso(),
                "bio": "",
                "avatar_url": None,
                "specialties": [],
                "total_sessions": 0,
                "protocols_shared": 0,
                "followers": set(),
                "following": set(),
                "badges": [],
                "verified": False,
            },
        )
        if target_id in actor["following"]:
            return {"status": "already_following"}
        actor["following"].add(target_id)
        _profiles[target_id]["followers"].add(user_id)
    return {"status": "followed"}


@router.delete("/profile/{path_user_id}/follow/{target_id}")
def unfollow_user(
    path_user_id: str,
    target_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Remove the caller's process-memory follow link to ``target_id``."""
    del path_user_id
    with _LOCK:
        actor = _profiles.get(user_id)
        if actor is None or target_id not in actor.get("following", set()):
            return {"status": "not_following"}
        actor["following"].discard(target_id)
        target = _profiles.get(target_id)
        if target is not None:
            target["followers"].discard(user_id)
    return {"status": "unfollowed"}


@router.get("/experts")
def list_experts(specialty: str | None = Query(None)) -> dict[str, Any]:
    """List community profiles marked as experts, optionally filtered by specialty."""
    with _LOCK:
        experts = [p for p in _profiles.values() if p["role"] == CommunityRole.EXPERT.value]
        if specialty:
            experts = [p for p in experts if specialty in p["specialties"]]
        views = [_profile_view(e) for e in experts]
    return {
        "experts": views,
        "count": len(views),
    }


# -----------------------------------------------------------------------------
# Marketplace routes
# -----------------------------------------------------------------------------


@router.post("/marketplace/share")
def share_protocol(
    request: ShareProtocolRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Publish a protocol to the process-memory marketplace under the caller's profile name."""
    visibility = _parse_visibility(request.visibility or "community")
    protocol_id = _new_protocol_id()
    with _LOCK:
        protocol: dict[str, Any] = {
            "protocol_id": protocol_id,
            "creator_id": user_id,
            "creator_name": _display_name(user_id),
            "name": request.name,
            "description": request.description,
            "goal": request.goal,
            "parameters": request.parameters,
            "visibility": visibility.value,
            "created_at": _now_iso(),
            "downloads": 0,
            "likes": 0,
            "rating": 0.0,
            "rating_count": 0,
            "rating_sum": 0.0,
            "tags": list(request.tags or []),
        }
        _protocols[protocol_id] = protocol
        _protocol_likes[protocol_id] = set()
        _protocol_ratings[protocol_id] = {}
        if user_id in _profiles:
            _profiles[user_id]["protocols_shared"] += 1
        view = _protocol_view(protocol)
    return {"status": "shared", "protocol": view}


def _sort_protocols(items: list[dict[str, Any]], sort_by: str) -> list[dict[str, Any]]:
    if sort_by == "downloads":
        return sorted(items, key=lambda p: p["downloads"], reverse=True)
    if sort_by == "likes":
        return sorted(items, key=lambda p: p["likes"], reverse=True)
    if sort_by == "rating":
        return sorted(items, key=lambda p: float(p["rating"]), reverse=True)
    return sorted(items, key=lambda p: p["created_at"], reverse=True)


@router.get("/marketplace/browse")
def browse_marketplace(
    goal: str | None = Query(None),
    tags: str | None = Query(None),
    sort_by: str = Query("downloads", pattern="^(downloads|rating|recent|likes)$"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List the shared protocols the caller may see, filtered, sorted and paged."""
    with _LOCK:
        items = [p for p in _protocols.values() if protocol_visible_to(p, user_id)]
        if goal:
            items = [p for p in items if p["goal"] == goal]
        if tags:
            tag_list = [t.strip() for t in tags.split(",") if t.strip()]
            items = [p for p in items if any(t in p["tags"] for t in tag_list)]
        items = _sort_protocols(items, sort_by)
        page = items[offset : offset + limit]
        views = [_protocol_view(p) for p in page]
    return {
        "protocols": views,
        "count": len(views),
        "offset": offset,
    }


@router.get("/marketplace/protocol/{protocol_id}")
def get_protocol(protocol_id: str, user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return a shared protocol the caller may see; 404 when absent or not visible."""
    with _LOCK:
        protocol = _require_protocol(protocol_id, user_id)
        return _protocol_view(protocol)


@router.post("/marketplace/protocol/{protocol_id}/download")
def download_protocol(
    protocol_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Add a visible shared protocol to the caller's library; ``downloads`` counts accounts.

    Only the account's first download adds one, so repeating cannot raise the count that
    orders the default browse.
    """
    with _LOCK:
        protocol = _require_protocol(protocol_id, user_id)
        library = _user_libraries.setdefault(user_id, [])
        if protocol_id not in library:
            library.append(protocol_id)
            protocol["downloads"] += 1
        downloads_count = protocol["downloads"]
    return {
        "status": "downloaded",
        "protocol_id": protocol_id,
        "downloads": downloads_count,
    }


@router.post("/marketplace/protocol/{protocol_id}/like")
def like_protocol(
    protocol_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record an idempotent like from the caller on a visible shared protocol."""
    with _LOCK:
        protocol = _require_protocol(protocol_id, user_id)
        likes = _protocol_likes.setdefault(protocol_id, set())
        if user_id not in likes:
            likes.add(user_id)
            protocol["likes"] = len(likes)
    return {"status": "liked", "protocol_id": protocol_id}


@router.post("/marketplace/protocol/{protocol_id}/rate")
def rate_protocol(
    protocol_id: str,
    request: RateProtocolRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Rate a shared protocol the caller may see, 1–5; one rating per account.

    A repeated rating by the same account replaces its earlier one, so ``rating_count``
    counts accounts and one account cannot move the average by repeating (since
    2026-11-24; before, every call was folded in).
    """
    with _LOCK:
        protocol = _require_protocol(protocol_id, user_id)
        ratings = _protocol_ratings.setdefault(protocol_id, {})
        ratings[user_id] = float(request.rating)
        protocol["rating_sum"] = math.fsum(ratings.values())
        protocol["rating_count"] = len(ratings)
        protocol["rating"] = protocol["rating_sum"] / protocol["rating_count"]
        new_rating = round(protocol["rating"], 2)
        rating_count = protocol["rating_count"]
    return {"status": "rated", "new_rating": new_rating, "rating_count": rating_count}


@router.get("/marketplace/library/{path_user_id}")
def get_user_library(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the authenticated caller's downloaded protocol library."""
    # A user's downloaded-protocol library is private to the token user.
    del path_user_id
    with _LOCK:
        ids = list(_user_libraries.get(user_id, []))
        views = [_protocol_view(_protocols[pid]) for pid in ids if pid in _protocols]
    return {
        "user_id": user_id,
        "protocols": views,
        "count": len(views),
    }


# -----------------------------------------------------------------------------
# Group session routes
# -----------------------------------------------------------------------------


@router.post("/sessions")
def create_group_session(
    request: CreateSessionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Create a process-memory community group session hosted by the caller."""
    mode = _parse_session_mode(request.mode)
    scheduled_iso: str | None = None
    if request.scheduled_time:
        try:
            scheduled = datetime.fromisoformat(request.scheduled_time)
        except ValueError as exc:
            raise HTTPException(400, "Invalid scheduled_time format") from exc
        scheduled_iso = scheduled.isoformat()
    session_id = _new_session_id()
    with _LOCK:
        host_name = _display_name(user_id)
        session = {
            "session_id": session_id,
            "host_id": user_id,
            "host_name": host_name,
            "title": request.title,
            "description": request.description,
            "mode": mode.value,
            "protocol": request.protocol,
            "max_participants": request.max_participants,
            "participants": {user_id: host_name},
            "status": "scheduled" if scheduled_iso else "active",
            "scheduled_time": scheduled_iso,
            "started_at": None,
            "chat_enabled": request.chat_enabled,
            "video_enabled": request.video_enabled,
        }
        _sessions[session_id] = session
        _session_chat[session_id] = []
        view = _session_view(session)
    return {"status": "created", "session": view}


# Static /sessions/active and /sessions/scheduled registered BEFORE
# dynamic /sessions/{session_id} so the literals match first. The
# standalone declares them in order which is reachable upstream;
# the compat shim preserves explicit ordering.
@router.get("/sessions/active")
def list_active_sessions() -> dict[str, Any]:
    """List currently active process-memory community group sessions."""
    with _LOCK:
        views = [_session_view(s) for s in _sessions.values() if s["status"] == "active"]
    return {"sessions": views, "count": len(views)}


@router.get("/sessions/scheduled")
def list_scheduled_sessions() -> dict[str, Any]:
    """List scheduled process-memory community group sessions."""
    with _LOCK:
        views = [_session_view(s) for s in _sessions.values() if s["status"] == "scheduled"]
    return {"sessions": views, "count": len(views)}


@router.get("/sessions/{session_id}")
def get_session(session_id: str) -> dict[str, Any]:
    """Return one process-memory community group session, else 404."""
    with _LOCK:
        session = _require_session(session_id)
        return _session_view(session)


@router.post("/sessions/{session_id}/join")
def join_session(
    session_id: str,
    request: JoinSessionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Join an active or scheduled group session when capacity allows or caller is already in."""
    with _LOCK:
        session = _require_session(session_id)
        if session["status"] not in ("active", "scheduled"):
            raise HTTPException(400, "Cannot join session (full or not available)")
        if (
            user_id not in session["participants"]
            and len(session["participants"]) >= session["max_participants"]
        ):
            raise HTTPException(400, "Cannot join session (full or not available)")
        session["participants"][user_id] = _display_name(user_id)
        view = _session_view(session)
    return {"status": "joined", "session": view}


@router.post("/sessions/{session_id}/leave")
def leave_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    user_name: str = Body("", embed=True),
) -> dict[str, Any]:
    """Remove the caller from a process-memory community group session."""
    del user_name  # accepted for contract parity, not stored
    with _LOCK:
        session = _require_session(session_id)
        if user_id in session["participants"]:
            del session["participants"][user_id]
            return {"status": "left"}
    return {"status": "not_in_session"}


@router.post("/sessions/{session_id}/start")
def start_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Transition a scheduled group session to active when invoked by its host."""
    with _LOCK:
        session = _require_session(session_id)
        if session["host_id"] != user_id or session["status"] == "active":
            raise HTTPException(403, "Cannot start session (not host or already active)")
        session["status"] = "active"
        session["started_at"] = _now_iso()
    return {"status": "started"}


@router.post("/sessions/{session_id}/end")
def end_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Mark a process-memory community group session ended when invoked by its host."""
    with _LOCK:
        session = _require_session(session_id)
        if session["host_id"] != user_id:
            raise HTTPException(403, "Cannot end session")
        session["status"] = "ended"
    return {"status": "ended"}


@router.post("/sessions/{session_id}/chat")
def send_chat_message(
    session_id: str,
    request: ChatMessageRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Append a bounded process-memory chat message from a session participant."""
    with _LOCK:
        session = _require_session(session_id)
        if not session["chat_enabled"] or session["status"] == "ended":
            raise HTTPException(400, "Cannot send message")
        if user_id not in session["participants"]:
            raise HTTPException(400, "Cannot send message")
        message = {
            "message_id": _new_message_id(),
            "user_id": user_id,
            "user_name": _display_name(user_id),
            "content": request.content,
            "timestamp": _now_iso(),
            "message_type": "text",
        }
        messages = _session_chat.setdefault(session_id, [])
        messages.append(message)
        del messages[:-MAX_CHAT_MESSAGES]
    return {
        "status": "sent",
        "message": {
            "message_id": message["message_id"],
            "user_name": message["user_name"],
            "content": message["content"],
            "timestamp": message["timestamp"],
        },
    }


@router.get("/sessions/{session_id}/chat")
def get_chat_messages(
    session_id: str,
    limit: int = Query(50, ge=1, le=500),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return recent process-memory chat history for a session participant."""
    # Reading the chat history is gated on membership, symmetric with sending,
    # and serves display names with an is_you flag rather than raw account ids.
    with _LOCK:
        session = _require_session(session_id)
        if user_id not in session["participants"]:
            raise HTTPException(403, "Not a session participant")
        messages = [
            {
                "message_id": m["message_id"],
                "user_name": m["user_name"],
                "content": m["content"],
                "timestamp": m["timestamp"],
                "type": m["message_type"],
                "is_you": m["user_id"] == user_id,
            }
            for m in _session_chat.get(session_id, [])[-limit:]
        ]
    return {
        "session_id": session_id,
        "messages": messages,
    }


# -----------------------------------------------------------------------------
# Challenge routes
# -----------------------------------------------------------------------------


@router.post("/challenges")
def create_challenge(
    request: CreateChallengeRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Create a process-memory community challenge authored by the caller."""
    try:
        challenge_type = ChallengeType(request.challenge_type)
    except ValueError as exc:
        raise HTTPException(400, "Invalid challenge type") from exc
    challenge_id = _new_challenge_id()
    start = _now()
    end = start + timedelta(days=request.duration_days)
    challenge: dict[str, Any] = {
        "challenge_id": challenge_id,
        "creator_id": user_id,
        "title": request.title,
        "description": request.description,
        "challenge_type": challenge_type.value,
        "goal_value": request.goal_value,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "participants": {},
        "rewards": list(request.rewards or []),
        "status": "active",
    }
    with _LOCK:
        _challenges[challenge_id] = challenge
        view = _challenge_view(challenge, user_id)
    return {"status": "created", "challenge": view}


# Static /challenges/active and /challenges/user/{user_id} registered
# BEFORE dynamic /challenges/{challenge_id} so the literals match first.
@router.get("/challenges/active")
def list_active_challenges(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """List the open challenges as the caller sees them."""
    with _LOCK:
        items = [c for c in _challenges.values() if c["status"] == "active"]
        return {
            "challenges": [_challenge_view(c, user_id) for c in items],
            "count": len(items),
        }


@router.get("/challenges/user/{path_user_id}")
def get_user_challenges(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List the challenges the caller joined.

    The path segment is ignored: which challenges an account takes part in is its own
    business, and answering for a named account would tell any caller who is in what.
    """
    del path_user_id
    with _LOCK:
        items = [c for c in _challenges.values() if user_id in c["participants"]]
        return {
            "user_id": user_id,
            "challenges": [_challenge_view(c, user_id) for c in items],
            "count": len(items),
        }


@router.get("/challenges/{challenge_id}")
def get_challenge(
    challenge_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return one challenge as the caller sees it."""
    with _LOCK:
        challenge = _require_challenge(challenge_id)
        return _challenge_view(challenge, user_id)


@router.post("/challenges/{challenge_id}/join")
def join_challenge(
    challenge_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Enrol the caller in an active process-memory community challenge."""
    with _LOCK:
        challenge = _require_challenge(challenge_id)
        if challenge["status"] != "active":
            raise HTTPException(400, "Cannot join challenge")
        if user_id in challenge["participants"]:
            raise HTTPException(400, "Cannot join challenge")
        challenge["participants"][user_id] = 0
    return {"status": "joined"}


@router.post("/challenges/{challenge_id}/progress")
def update_challenge_progress(
    challenge_id: str,
    progress: int = Body(..., embed=True),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record the caller's own self-reported progress on a challenge it joined."""
    if progress < 0 or progress > MAX_CHALLENGE_PROGRESS:
        raise HTTPException(400, "Cannot update progress")
    with _LOCK:
        challenge = _require_challenge(challenge_id)
        if user_id not in challenge["participants"]:
            raise HTTPException(400, "Cannot update progress")
        challenge["participants"][user_id] = progress
    return {"status": "updated", "progress": progress, "progress_source": PROGRESS_SOURCE}


# -----------------------------------------------------------------------------
# Status
# -----------------------------------------------------------------------------


@router.get("/status")
def get_community_status(_operator: str = Depends(require_operator)) -> dict[str, Any]:
    """Report platform-wide community counts; operators only."""
    with _LOCK:
        return {
            "name": "Social & Community",
            "status": "active",
            "stats": {
                "profiles": len(_profiles),
                "shared_protocols": len(_protocols),
                "active_sessions": sum(1 for s in _sessions.values() if s["status"] == "active"),
                "active_challenges": sum(
                    1 for c in _challenges.values() if c["status"] == "active"
                ),
            },
        }


def erase_user_data(user_id: str) -> int:
    """Erase all process-memory community records belonging to ``user_id``.

    Removes the account's profile, social graph links, library, shared
    protocols, likes and ratings on other protocols (recomputing counts and
    averages), hosted sessions, session memberships and chat messages, and
    challenge ownership or participation under :data:`_LOCK`.
    """
    removed = 0
    with _LOCK:
        if _profiles.pop(user_id, None) is not None:
            removed += 1
        for profile in _profiles.values():
            if user_id in profile["followers"]:
                profile["followers"].discard(user_id)
                removed += 1
            if user_id in profile["following"]:
                profile["following"].discard(user_id)
                removed += 1

        library = _user_libraries.pop(user_id, None)
        if library is not None:
            removed += len(library) or 1
            for pid in library:
                downloaded = _protocols.get(pid)
                if downloaded is not None and downloaded["downloads"] > 0:
                    downloaded["downloads"] -= 1

        owned_protocols = [
            pid for pid, proto in _protocols.items() if proto.get("creator_id") == user_id
        ]
        owned_protocol_set = set(owned_protocols)
        for pid in owned_protocols:
            del _protocols[pid]
            _protocol_likes.pop(pid, None)
            _protocol_ratings.pop(pid, None)
            removed += 1
        if owned_protocol_set:
            for lib in _user_libraries.values():
                lib[:] = [pid for pid in lib if pid not in owned_protocol_set]

        for pid, proto in _protocols.items():
            likes = _protocol_likes.get(pid)
            if likes is not None and user_id in likes:
                likes.discard(user_id)
                proto["likes"] = len(likes)
                removed += 1
            ratings = _protocol_ratings.get(pid)
            if ratings is not None and user_id in ratings:
                del ratings[user_id]
                proto["rating_sum"] = math.fsum(ratings.values())
                proto["rating_count"] = len(ratings)
                proto["rating"] = (
                    proto["rating_sum"] / proto["rating_count"] if proto["rating_count"] else 0.0
                )
                removed += 1

        hosted_sessions = [sid for sid, sess in _sessions.items() if sess.get("host_id") == user_id]
        for sid in hosted_sessions:
            del _sessions[sid]
            chat = _session_chat.pop(sid, [])
            removed += 1 + len(chat)

        for sid, sess in _sessions.items():
            if user_id in sess["participants"]:
                del sess["participants"][user_id]
                removed += 1
            session_chat = _session_chat.get(sid)
            if session_chat:
                kept = [msg for msg in session_chat if msg.get("user_id") != user_id]
                dropped = len(session_chat) - len(kept)
                if dropped:
                    session_chat[:] = kept
                    removed += dropped

        created_challenges = [
            cid for cid, chal in _challenges.items() if chal.get("creator_id") == user_id
        ]
        for cid in created_challenges:
            del _challenges[cid]
            removed += 1
        for chal in _challenges.values():
            if user_id in chal["participants"]:
                del chal["participants"][user_id]
                removed += 1
    return removed
