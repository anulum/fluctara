# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Community Suite
"""Social & community suite: protocol marketplace, group sessions, challenges, user profiles."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from threading import RLock
from typing import Any

from fluctara.first_use import made_once


class CommunityRole(StrEnum):
    """A member's role; experts and practitioners make up the expert directory."""

    MEMBER = "member"
    CONTRIBUTOR = "contributor"
    EXPERT = "expert"
    PRACTITIONER = "practitioner"
    ADMIN = "admin"


class ProtocolVisibility(StrEnum):
    """Who may see a shared protocol; see :func:`protocol_visible_to`."""

    PRIVATE = "private"
    FRIENDS = "friends"
    COMMUNITY = "community"
    PUBLIC = "public"


#: Visibilities every signed-in account may see; ``private`` is the creator's alone and
#: ``friends`` the creator's and their friends' (see :func:`protocol_visible_to`).
SHARED_VISIBILITIES: frozenset[str] = frozenset(
    {ProtocolVisibility.PUBLIC.value, ProtocolVisibility.COMMUNITY.value}
)


def protocol_visible_to(
    protocol: dict[str, Any],
    viewer: str | None,
    *,
    is_friend: Callable[[str, str], bool] | None = None,
) -> bool:
    """Whether ``viewer`` may see a shared protocol.

    Shared visibilities are open to everyone; a hidden one to its creator, and a ``friends``
    one also to an account ``is_friend(creator, viewer)`` accepts. Without ``is_friend``
    nobody but the creator counts as a friend. A record without a visibility counts as
    public, as :meth:`share_protocol` defaults; a ``None`` or empty viewer sees only the
    shared visibilities.
    """
    visibility = str(protocol.get("visibility", ProtocolVisibility.PUBLIC.value))
    if visibility in SHARED_VISIBILITIES:
        return True
    if not viewer:
        return False
    creator = str(protocol.get("creator_id") or "")
    if creator == viewer:
        return True
    return (
        visibility == ProtocolVisibility.FRIENDS.value
        and is_friend is not None
        and bool(creator)
        and is_friend(creator, viewer)
    )


class ChallengeType(StrEnum):
    """What a challenge measures."""

    STREAK = "streak"
    DURATION = "duration"
    GOAL_COMPLETION = "goal_completion"
    CONSISTENCY = "consistency"
    EXPLORATION = "exploration"


class SessionMode(StrEnum):
    """How a group session runs: in sync, guided by its host, or freeform."""

    SYNCHRONIZED = "synchronized"
    GUIDED = "guided"
    FREEFORM = "freeform"


@dataclass
class UserProfile:
    """A community profile: role, bio, specialties, counts, badges and verification."""

    user_id: str
    display_name: str
    role: str = CommunityRole.MEMBER.value
    joined_date: str = ""
    bio: str = ""
    avatar_url: str = ""
    specialties: list[str] = field(default_factory=list)
    total_sessions: int = 0
    protocols_shared: int = 0
    followers: int = 0
    following: int = 0
    badges: list[str] = field(default_factory=list)
    verified: bool = False


@dataclass
class SharedProtocol:
    """A protocol shared by a member, with its visibility, counters, rating, tags and reviews."""

    protocol_id: str
    creator_id: str
    creator_name: str
    name: str
    description: str
    goal: str
    parameters: dict[str, Any]
    visibility: str = ProtocolVisibility.PUBLIC.value
    created_at: str = ""
    updated_at: str = ""
    downloads: int = 0
    likes: int = 0
    rating: float = 0.0
    rating_count: int = 0
    tags: list[str] = field(default_factory=list)
    reviews: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class GroupSession:
    """A hosted group session: mode, protocol, participants, status and schedule."""

    session_id: str
    host_id: str
    host_name: str
    title: str
    description: str
    mode: str
    protocol: dict[str, Any]
    max_participants: int
    participants: list[str] = field(default_factory=list)
    status: str = "scheduled"
    scheduled_time: str = ""
    started_at: str | None = None
    ended_at: str | None = None
    chat_enabled: bool = True


@dataclass
class Challenge:
    """A challenge with a goal, a date range, each participant's progress and a leaderboard."""

    challenge_id: str
    creator_id: str
    title: str
    description: str
    challenge_type: str
    goal_value: float
    start_date: str
    end_date: str
    participants: dict[str, float] = field(default_factory=dict)
    rewards: list[str] = field(default_factory=list)
    leaderboard: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ChatMessage:
    """One message posted in a group session."""

    message_id: str
    session_id: str
    user_id: str
    user_name: str
    content: str
    timestamp: str
    message_type: str = "text"


_SEED_PROTOCOLS = [
    {
        "creator_id": "system",
        "creator_name": "Fluctara Team",
        "name": "Morning Focus Boost",
        "description": "14Hz beta entrainment for morning productivity.",
        "goal": "focus",
        "parameters": {"carrier_hz": 200.0, "beat_hz": 14.0, "duration_min": 20},
        "tags": ["morning", "productivity", "beta"],
        "visibility": ProtocolVisibility.PUBLIC.value,
    },
    {
        "creator_id": "system",
        "creator_name": "Fluctara Team",
        "name": "Deep Relaxation",
        "description": "Alpha drift protocol for end-of-day unwinding.",
        "goal": "relaxation",
        "parameters": {"carrier_hz": 180.0, "beat_hz": 10.0, "duration_min": 30},
        "tags": ["evening", "stress-relief", "alpha"],
        "visibility": ProtocolVisibility.PUBLIC.value,
    },
    {
        "creator_id": "system",
        "creator_name": "Fluctara Team",
        "name": "Sleep Induction",
        "description": "Delta entrainment for sleep onset.",
        "goal": "sleep",
        "parameters": {"carrier_hz": 120.0, "beat_hz": 2.0, "duration_min": 45},
        "tags": ["sleep", "delta", "insomnia"],
        "visibility": ProtocolVisibility.PUBLIC.value,
    },
    {
        "creator_id": "system",
        "creator_name": "Fluctara Team",
        "name": "Creative Flow",
        "description": "Theta-alpha boundary for ideation and creativity.",
        "goal": "creativity",
        "parameters": {"carrier_hz": 190.0, "beat_hz": 7.5, "duration_min": 25},
        "tags": ["creativity", "theta", "flow"],
        "visibility": ProtocolVisibility.PUBLIC.value,
    },
    {
        "creator_id": "system",
        "creator_name": "Fluctara Team",
        "name": "Heart Coherence",
        "description": "10Hz coherence training with HRV feedback integration.",
        "goal": "coherence",
        "parameters": {"carrier_hz": 170.0, "beat_hz": 10.0, "duration_min": 20},
        "tags": ["hrv", "coherence", "stress"],
        "visibility": ProtocolVisibility.PUBLIC.value,
    },
]

_SEED_CHALLENGES: list[dict[str, Any]] = [
    {
        "creator_id": "system",
        "title": "7-Day Consistency Challenge",
        "description": "Complete one session every day for 7 days.",
        "challenge_type": ChallengeType.STREAK.value,
        "goal_value": 7.0,
        "rewards": ["Consistency badge", "7-day streak icon"],
    },
    {
        "creator_id": "system",
        "title": "Sleep Month Challenge",
        "description": "Log 600 minutes of sleep protocol in 30 days.",
        "challenge_type": ChallengeType.DURATION.value,
        "goal_value": 600.0,
        "rewards": ["Sleep master badge"],
    },
    {
        "creator_id": "system",
        "title": "Goal Explorer",
        "description": "Try 5 different protocol goals.",
        "challenge_type": ChallengeType.EXPLORATION.value,
        "goal_value": 5.0,
        "rewards": ["Explorer badge"],
    },
]


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _uid() -> str:
    return uuid.uuid4().hex[:16]


class ProtocolMarketplace:
    """Shared protocols in memory, seeded with built-in ones; no route uses this class.

    The marketplace routes use :class:`~fluctara.community.orm_store.ORMCommunityStore`.
    Here browse lists public shares only, while get and download do not check visibility.
    """

    def __init__(self) -> None:
        """Start with the seed protocols and empty libraries."""
        self._protocols: dict[str, SharedProtocol] = {}
        self._user_libraries: dict[str, set[str]] = {}
        for seed in _SEED_PROTOCOLS:
            self._seed(seed)

    def _seed(self, data: dict[str, Any]) -> None:
        pid = _uid()
        p = SharedProtocol(
            protocol_id=pid,
            created_at=_now(),
            updated_at=_now(),
            downloads=0,
            likes=0,
            rating=0.0,
            rating_count=0,
            **data,
        )
        self._protocols[pid] = p

    def share_protocol(
        self, creator_id: str, creator_name: str, data: dict[str, Any]
    ) -> SharedProtocol:
        """Share a protocol from ``data`` (``name`` required); public unless it says otherwise."""
        pid = _uid()
        p = SharedProtocol(
            protocol_id=pid,
            creator_id=creator_id,
            creator_name=creator_name,
            name=data["name"],
            description=data.get("description", ""),
            goal=data.get("goal", "meditation"),
            parameters=data.get("parameters", {}),
            visibility=data.get("visibility", ProtocolVisibility.PUBLIC.value),
            created_at=_now(),
            updated_at=_now(),
            tags=data.get("tags", []),
        )
        self._protocols[pid] = p
        return p

    def browse_protocols(
        self,
        goal: str | None = None,
        tags: list[str] | None = None,
        sort_by: str = "downloads",
        limit: int = 20,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Page through public shares by goal and any tag, sorted by key (downloads default)."""
        results = [
            p for p in self._protocols.values() if p.visibility == ProtocolVisibility.PUBLIC.value
        ]
        if goal:
            results = [p for p in results if p.goal == goal]
        if tags:
            results = [p for p in results if any(t in p.tags for t in tags)]
        key_fn = {
            "downloads": lambda p: p.downloads,
            "likes": lambda p: p.likes,
            "rating": lambda p: p.rating,
            "recent": lambda p: p.created_at,
        }.get(sort_by, lambda p: p.downloads)
        results.sort(key=key_fn, reverse=True)
        return [asdict(p) for p in results[offset : offset + limit]]

    def get_protocol(self, protocol_id: str) -> dict[str, Any] | None:
        """Return a share by id whatever its visibility, or ``None``."""
        p = self._protocols.get(protocol_id)
        return asdict(p) if p else None

    def download_protocol(self, protocol_id: str, user_id: str) -> dict[str, Any] | None:
        """Add the share to the user's library and return it; ``None`` when absent.

        ``downloads`` counts accounts: only an account's first download of a share adds one.
        """
        p = self._protocols.get(protocol_id)
        if not p:
            return None
        library = self._user_libraries.setdefault(user_id, set())
        if protocol_id not in library:
            library.add(protocol_id)
            p.downloads += 1
        return asdict(p)

    def like_protocol(self, protocol_id: str) -> dict[str, Any] | None:
        """Count a like (repeats count again); ``None`` when absent."""
        p = self._protocols.get(protocol_id)
        if not p:
            return None
        p.likes += 1
        return asdict(p)

    def rate_protocol(self, protocol_id: str, rating: float) -> dict[str, Any] | None:
        """Fold a rating, clamped to 1–5, into the running mean; ``None`` when absent."""
        p = self._protocols.get(protocol_id)
        if not p:
            return None
        rating = max(1.0, min(5.0, rating))
        total = p.rating * p.rating_count + rating
        p.rating_count += 1
        p.rating = round(total / p.rating_count, 2)
        return asdict(p)

    def get_user_library(self, user_id: str) -> list[dict[str, Any]]:
        """Return the protocols the user has downloaded."""
        pids = self._user_libraries.get(user_id, set())
        return [asdict(self._protocols[pid]) for pid in pids if pid in self._protocols]


class GroupSessionManager:
    """Group sessions and their chat in memory; no route uses this class.

    The routes use the ORM store, which keeps transcripts participant-private; here
    :meth:`get_messages` and :meth:`send_message` do not check membership.
    """

    def __init__(self) -> None:
        """Start with no sessions."""
        self._lock = RLock()
        self._sessions: dict[str, GroupSession] = {}
        self._messages: dict[str, list[ChatMessage]] = {}

    def create_session(self, host_id: str, host_name: str, data: dict[str, Any]) -> GroupSession:
        """Schedule a session from ``data`` (``title`` required) with the host as first member."""
        sid = _uid()
        s = GroupSession(
            session_id=sid,
            host_id=host_id,
            host_name=host_name,
            title=data["title"],
            description=data.get("description", ""),
            mode=data.get("mode", SessionMode.GUIDED.value),
            protocol=data.get("protocol", {}),
            max_participants=data.get("max_participants", 10),
            scheduled_time=data.get("scheduled_time", _now()),
            participants=[host_id],
        )
        with self._lock:
            self._sessions[sid] = s
            self._messages[sid] = []
            return s

    def join_session(self, session_id: str, user_id: str) -> dict[str, Any] | None:
        """Join a scheduled or active session; ``{"error": "session full"}`` at capacity."""
        with self._lock:
            s = self._sessions.get(session_id)
            if not s or s.status not in ("scheduled", "active"):
                return None
            if len(s.participants) >= s.max_participants:
                return {"error": "session full"}
            if user_id not in s.participants:
                s.participants.append(user_id)
            return asdict(s)

    def leave_session(self, session_id: str, user_id: str) -> dict[str, Any] | None:
        """Leave a session; ``None`` when it does not exist."""
        with self._lock:
            s = self._sessions.get(session_id)
            if not s:
                return None
            if user_id in s.participants:
                s.participants.remove(user_id)
            return asdict(s)

    def start_session(self, session_id: str, host_id: str) -> dict[str, Any] | None:
        """Start once as host. Completed sessions cannot restart."""
        with self._lock:
            s = self._sessions.get(session_id)
            if not s or s.host_id != host_id or s.status == "completed":
                return None
            if s.status == "scheduled":
                s.status = "active"
                s.started_at = _now()
            return asdict(s)

    def end_session(self, session_id: str, host_id: str) -> dict[str, Any] | None:
        """Mark the session completed; only its host may, else ``None``."""
        with self._lock:
            s = self._sessions.get(session_id)
            if not s or s.host_id != host_id:
                return None
            if s.status != "completed":
                s.status = "completed"
                s.ended_at = _now()
            return asdict(s)

    def send_message(
        self, session_id: str, user_id: str, user_name: str, content: str
    ) -> dict[str, Any] | None:
        """Post a message unless the session is missing or completed."""
        with self._lock:
            session = self._sessions.get(session_id)
            if not session or session.status == "completed":
                return None
            msg = ChatMessage(
                message_id=_uid(),
                session_id=session_id,
                user_id=user_id,
                user_name=user_name,
                content=content,
                timestamp=_now(),
            )
            self._messages[session_id].append(msg)
            return asdict(msg)

    def get_messages(self, session_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """Return the session's last ``limit`` messages, oldest first."""
        with self._lock:
            msgs = self._messages.get(session_id, [])
            return [asdict(m) for m in msgs[-limit:]]

    def list_active_sessions(self) -> list[dict[str, Any]]:
        """Return every active session."""
        with self._lock:
            return [asdict(s) for s in self._sessions.values() if s.status == "active"]

    def list_scheduled_sessions(self) -> list[dict[str, Any]]:
        """Return every scheduled session."""
        with self._lock:
            return [asdict(s) for s in self._sessions.values() if s.status == "scheduled"]


class ChallengeManager:
    """Challenges in memory, seeded with built-in ones running 30 days from start-up."""

    def __init__(self) -> None:
        """Seed the built-in challenges from today to 30 days ahead."""
        self._challenges: dict[str, Challenge] = {}
        today_dt = datetime.now(UTC).date()
        today = today_dt.isoformat()
        # End date: 30 days from now (avoids day=28 truncation on 29/30/31)
        end_30 = str(today_dt + timedelta(days=30))
        for seed in _SEED_CHALLENGES:
            cid = _uid()
            c = Challenge(
                challenge_id=cid,
                start_date=today,
                end_date=end_30,
                rewards=list(seed.get("rewards", [])),
                creator_id=str(seed["creator_id"]),
                title=str(seed["title"]),
                description=str(seed["description"]),
                challenge_type=str(seed["challenge_type"]),
                goal_value=float(seed["goal_value"]),
            )
            self._challenges[cid] = c

    def create_challenge(self, creator_id: str, data: dict[str, Any]) -> Challenge:
        """Create a challenge from ``data`` (``title`` required); default: a 7-day streak, today."""
        cid = _uid()
        c = Challenge(
            challenge_id=cid,
            creator_id=creator_id,
            title=data["title"],
            description=data.get("description", ""),
            challenge_type=data.get("challenge_type", ChallengeType.STREAK.value),
            goal_value=float(data.get("goal_value", 7)),
            start_date=data.get("start_date", _now()[:10]),
            end_date=data.get("end_date", _now()[:10]),
            rewards=data.get("rewards", []),
        )
        self._challenges[cid] = c
        return c

    def join_challenge(self, challenge_id: str, user_id: str) -> dict[str, Any] | None:
        """Join a challenge at zero progress; ``None`` when it does not exist."""
        c = self._challenges.get(challenge_id)
        if not c:
            return None
        if user_id not in c.participants:
            c.participants[user_id] = 0.0
        return asdict(c)

    def update_progress(
        self, challenge_id: str, user_id: str, value: float
    ) -> dict[str, Any] | None:
        """Add ``value`` to a participant's progress and rebuild the leaderboard; else ``None``."""
        c = self._challenges.get(challenge_id)
        if not c or user_id not in c.participants:
            return None
        c.participants[user_id] = c.participants[user_id] + value
        c.leaderboard = sorted(
            [{"user_id": uid, "progress": prog} for uid, prog in c.participants.items()],
            key=lambda x: x["progress"],
            reverse=True,
        )
        return asdict(c)

    def get_active_challenges(self) -> list[dict[str, Any]]:
        """Return the challenges whose end date is today or later."""
        today = datetime.now(UTC).date().isoformat()
        return [asdict(c) for c in self._challenges.values() if c.end_date >= today]

    def get_user_challenges(self, user_id: str) -> list[dict[str, Any]]:
        """Return the challenges the user has joined."""
        return [asdict(c) for c in self._challenges.values() if user_id in c.participants]


class CommunitySuite:
    """Facade over the protocol marketplace, group sessions, challenges and profiles."""

    def __init__(self) -> None:
        """Compose the marketplace, sessions and challenges with no profiles yet."""
        self._profiles: dict[str, UserProfile] = {}
        self._following: dict[str, set[str]] = {}
        self.marketplace = ProtocolMarketplace()
        self.sessions = GroupSessionManager()
        self.challenges = ChallengeManager()

    def create_profile(
        self, user_id: str, display_name: str, data: dict[str, Any] | None = None
    ) -> UserProfile:
        """Create (or replace) the user's profile with bio, avatar and specialties from ``data``."""
        data = data or {}
        p = UserProfile(
            user_id=user_id,
            display_name=display_name,
            joined_date=_now(),
            bio=data.get("bio", ""),
            avatar_url=data.get("avatar_url", ""),
            specialties=data.get("specialties", []),
        )
        self._profiles[user_id] = p
        return p

    def get_profile(self, user_id: str) -> dict[str, Any] | None:
        """Return the user's profile, or ``None``."""
        p = self._profiles.get(user_id)
        return asdict(p) if p else None

    def update_profile(self, user_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        """Update bio, avatar and specialties only; ``None`` when there is no profile."""
        p = self._profiles.get(user_id)
        if not p:
            return None
        for k in ("bio", "avatar_url", "specialties"):
            if k in updates:
                setattr(p, k, updates[k])
        return asdict(p)

    def follow_user(self, follower_id: str, target_id: str) -> dict[str, str]:
        """Follow ``target_id``; the counters rise on every call, even a repeated follow."""
        self._following.setdefault(follower_id, set()).add(target_id)
        if target_id in self._profiles:
            self._profiles[target_id].followers += 1
        if follower_id in self._profiles:
            self._profiles[follower_id].following += 1
        return {"follower": follower_id, "following": target_id}

    def unfollow_user(self, follower_id: str, target_id: str) -> dict[str, str]:
        """Unfollow ``target_id``; the counters fall (not below 0) even if there was no follow."""
        self._following.get(follower_id, set()).discard(target_id)
        if target_id in self._profiles:
            self._profiles[target_id].followers = max(0, self._profiles[target_id].followers - 1)
        if follower_id in self._profiles:
            self._profiles[follower_id].following = max(
                0, self._profiles[follower_id].following - 1
            )
        return {"unfollowed": target_id}

    def award_badge(self, user_id: str, badge: str) -> dict[str, Any] | None:
        """Add a badge once; ``None`` when there is no profile."""
        p = self._profiles.get(user_id)
        if not p:
            return None
        if badge not in p.badges:
            p.badges.append(badge)
        return asdict(p)

    def get_experts(self) -> list[dict[str, Any]]:
        """Return expert and practitioner profiles, most followed first."""
        experts = [
            p
            for p in self._profiles.values()
            if p.role in (CommunityRole.EXPERT.value, CommunityRole.PRACTITIONER.value)
        ]
        return [asdict(e) for e in sorted(experts, key=lambda x: x.followers, reverse=True)]


_instance: CommunitySuite | None = None


@made_once
def get_suite() -> CommunitySuite:
    """Return the process-wide community suite, created on first use."""
    global _instance
    if _instance is None:
        _instance = CommunitySuite()
    return _instance
