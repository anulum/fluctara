# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Community Store
"""ORM-backed community store — protocols, group sessions, challenges, social."""

from __future__ import annotations

import math
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.community.suite import ProtocolVisibility, protocol_visible_to
from fluctara.db.persistent import PersistentEngineMixin


def _require_finite_number(value: Any, *, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    return float(value)


class ORMCommunityStore(PersistentEngineMixin):
    """Unified community store with persistent storage."""

    _engine_name = "community"

    def __init__(self, db: Session | None = None):
        """Bind the store to ``db``, or keep records in memory without one."""
        self._init_persistent(db)

    def _is_friend(self, creator: str, viewer: str) -> bool:
        """Whether ``viewer`` is ``creator``'s friend in the rewards store, read now.

        Friendship lives with the database, so a store kept in memory has no friends and a
        ``friends`` share stays its creator's.
        """
        if self._db is None:
            return False
        from fluctara.rewards.store import RewardsStore

        return RewardsStore(self._db).are_friends(creator, viewer)

    def _visibility_rule(self, protocol_id: str, viewer: str | None) -> Callable[[str, str], bool]:
        """Decide friendship for one protocol before a locked update, which must not read.

        Returns the ``is_friend`` answer for :func:`protocol_visible_to`, true only for this
        protocol's creator and ``viewer`` when they are friends.
        """
        stored = self._load("shared_protocol", protocol_id)
        creator = str(stored.get("creator_id") or "") if stored else ""
        friends = (
            stored is not None
            and stored.get("visibility") == ProtocolVisibility.FRIENDS.value
            and bool(viewer)
            and self._is_friend(creator, str(viewer))
        )
        return lambda c, v: friends and c == creator and v == viewer

    # --- Profile ---

    def create_profile(
        self, user_id: str, display_name: str, extras: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Create (or replace) the profile with bio, avatar and specialties from ``extras``."""
        data = {
            "user_id": user_id,
            "display_name": display_name,
            "bio": (extras or {}).get("bio", ""),
            "avatar_url": (extras or {}).get("avatar_url", ""),
            "specialties": (extras or {}).get("specialties", []),
            "badges": [],
            "followers": [],
            "following": [],
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("profile", user_id, data, user_id=user_id)
        return data

    def get_profile(self, user_id: str) -> dict[str, Any] | None:
        """Return the user's profile, or ``None``."""
        return self._load("profile", user_id)

    def update_profile(self, user_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        """Atomically merge ``updates`` into the profile; ``None`` if absent."""

        def _apply(p: dict[str, Any]) -> dict[str, Any]:
            p.update(updates)
            return p

        return self._mutate("profile", user_id, _apply, user_id=user_id)

    def follow_user(self, follower_id: str, target_id: str) -> dict[str, Any]:
        """Record that ``follower_id`` follows ``target_id`` (one record per pair)."""
        key = f"{follower_id}_{target_id}"
        data = {
            "follower_id": follower_id,
            "target_id": target_id,
            "followed_at": datetime.now(UTC).isoformat(),
        }
        self._store("follow", key, data, user_id=follower_id)
        return {"status": "followed", **data}

    def unfollow_user(self, follower_id: str, target_id: str) -> dict[str, Any]:
        """Remove the follow record of the pair, whether or not it existed."""
        key = f"{follower_id}_{target_id}"
        self._delete("follow", key)
        return {"status": "unfollowed"}

    def award_badge(self, user_id: str, badge: str) -> dict[str, Any] | None:
        """Atomically add ``badge`` to the profile once; ``None`` if no profile.

        Awarding a badge the profile already holds changes nothing, so the stored
        list never repeats a badge.
        """

        def _apply(p: dict[str, Any]) -> dict[str, Any]:
            badges = list(p.get("badges") or [])
            if badge not in badges:
                badges.append(badge)
            p["badges"] = badges
            return p

        return self._mutate("profile", user_id, _apply, user_id=user_id)

    def remove_badge(self, user_id: str, badge: str) -> dict[str, Any] | None:
        """Atomically remove every copy of ``badge``; ``None`` if no profile.

        Removing a badge the profile does not hold changes nothing. Every copy goes,
        because the badge route used to append on every call, so a stored list can
        hold one badge more than once.
        """

        def _apply(p: dict[str, Any]) -> dict[str, Any]:
            p["badges"] = [held for held in p.get("badges") or [] if held != badge]
            return p

        return self._mutate("profile", user_id, _apply, user_id=user_id)

    def get_experts(self) -> list[dict[str, Any]]:
        """Return all profiles that list a specialty; specialties are self-declared."""
        profiles = self._list_entities("profile", limit=None)
        return [p for p in profiles if p.get("specialties")]

    # --- Marketplace ---

    def share_protocol(
        self, creator_id: str, creator_name: str, data: dict[str, Any]
    ) -> dict[str, Any]:
        """Share a protocol owned by ``creator_id``; public unless ``data`` says otherwise."""
        pid = uuid.uuid4().hex[:16]
        rec = {
            "protocol_id": pid,
            "creator_id": creator_id,
            "creator_name": creator_name,
            "name": data.get("name", ""),
            "description": data.get("description", ""),
            "goal": data.get("goal", ""),
            "parameters": data.get("parameters", {}),
            "visibility": data.get("visibility", "public"),
            "tags": data.get("tags", []),
            "downloads": 0,
            "likes": 0,
            "rating": 0.0,
            "rating_count": 0,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("shared_protocol", pid, rec, user_id=creator_id)
        return rec

    def browse_protocols(
        self,
        goal: str | None = None,
        tags: list[str] | None = None,
        sort_by: str = "downloads",
        limit: int = 20,
        offset: int = 0,
        viewer: str | None = None,
    ) -> list[dict[str, Any]]:
        """Filter, sort, and page all shared protocols visible to ``viewer``."""
        all_p = [
            p
            for p in self._list_entities("shared_protocol", limit=None)
            if protocol_visible_to(p, viewer, is_friend=self._is_friend)
        ]
        if goal:
            all_p = [p for p in all_p if p.get("goal") == goal]
        if tags:
            all_p = [p for p in all_p if set(tags) & set(p.get("tags", []))]
        sort_keys: dict[str, Callable[[dict[str, Any]], Any]] = {
            "downloads": lambda p: p.get("downloads", 0),
            "likes": lambda p: p.get("likes", 0),
            "rating": lambda p: p.get("rating", 0.0),
            "recent": lambda p: p.get("created_at", ""),
            "newest": lambda p: p.get("created_at", ""),
        }
        all_p.sort(key=sort_keys.get(sort_by, sort_keys["downloads"]), reverse=True)
        return all_p[offset : offset + limit]

    def get_shared_protocol(
        self, protocol_id: str, viewer: str | None = None
    ) -> dict[str, Any] | None:
        """Return the shared protocol when ``viewer`` may see it, else ``None``."""
        protocol = self._load("shared_protocol", protocol_id)
        visible = protocol is not None and protocol_visible_to(
            protocol, viewer, is_friend=self._is_friend
        )
        return protocol if visible else None

    def download_protocol(self, protocol_id: str, user_id: str) -> dict[str, Any] | None:
        """Deliver a visible protocol and count the account once; ``None`` if absent or hidden.

        ``downloads`` counts accounts: a repeated download by the same account still returns
        the protocol but adds nothing, so one account cannot raise the count that orders the
        default browse. Downloads counted before 2026-12-03, when every call added one, stay
        as the baseline. The account's download record and the counter change under the
        protocol's key lock.
        """
        if not user_id:
            raise ValueError("a download needs the downloading account")
        is_friend = self._visibility_rule(protocol_id, user_id)
        download_id = self._vote_id(user_id, protocol_id)

        def _apply(p: dict[str, Any]) -> dict[str, Any] | None:
            if not protocol_visible_to(p, user_id, is_friend=is_friend):
                return None
            if self._load("protocol_download", download_id) is None:
                self._store(
                    "protocol_download",
                    download_id,
                    {
                        "protocol_id": protocol_id,
                        "user_id": user_id,
                        "downloaded_at": datetime.now(UTC).isoformat(),
                    },
                    user_id=user_id,
                )
                p["downloads"] = p.get("downloads", 0) + 1
            return p

        return self._mutate("shared_protocol", protocol_id, _apply)

    @staticmethod
    def _vote_id(user_id: str, protocol_id: str) -> str:
        """Identify an account's like, rating or download of a protocol by a unique id."""
        return f"{len(user_id)}:{user_id}:{protocol_id}"

    def like_protocol(self, protocol_id: str, viewer: str) -> dict[str, Any] | None:
        """Count ``viewer``'s like once; ``None`` if absent or not visible to ``viewer``.

        A repeated like by the same account changes nothing, so ``likes`` counts accounts.
        Likes counted before 2026-11-24, when every call added one, stay as the baseline.
        The account's like record and the counter change under the protocol's key lock.
        """
        if not viewer:
            raise ValueError("a like needs the liking account")
        is_friend = self._visibility_rule(protocol_id, viewer)
        like_id = self._vote_id(viewer, protocol_id)

        def _apply(p: dict[str, Any]) -> dict[str, Any] | None:
            if not protocol_visible_to(p, viewer, is_friend=is_friend):
                return None
            if self._load("protocol_like", like_id) is None:
                self._store(
                    "protocol_like",
                    like_id,
                    {
                        "protocol_id": protocol_id,
                        "user_id": viewer,
                        "liked_at": datetime.now(UTC).isoformat(),
                    },
                    user_id=viewer,
                )
                p["likes"] = p.get("likes", 0) + 1
            return p

        return self._mutate("shared_protocol", protocol_id, _apply)

    def rate_protocol(self, protocol_id: str, rating: float, viewer: str) -> dict[str, Any] | None:
        """Keep ``viewer``'s finite 1–5 ``rating`` once; ``None`` if absent or not visible.

        A repeated rating by the same account replaces its earlier one, so
        ``rating_count`` counts accounts and one account cannot move the average by
        repeating. Ratings stored before 2026-11-24, when every call was folded in, stay
        in the average as its baseline. The account's rating record and the average
        change under the protocol's key lock, so concurrent ratings stay consistent.
        """
        rating_val = _require_finite_number(rating, name="rating")
        if not 1.0 <= rating_val <= 5.0:
            raise ValueError("rating must be between 1 and 5")
        if not viewer:
            raise ValueError("a rating needs the rating account")
        is_friend = self._visibility_rule(protocol_id, viewer)
        rating_id = self._vote_id(viewer, protocol_id)

        def _apply(p: dict[str, Any]) -> dict[str, Any] | None:
            if not protocol_visible_to(p, viewer, is_friend=is_friend):
                return None
            previous = self._load("protocol_rating", rating_id)
            count = int(p.get("rating_count", 0))
            total = float(p.get("rating", 0.0)) * count
            if previous is None:
                count += 1
                total += rating_val
            else:
                total += rating_val - float(previous["rating"])
            p["rating"] = total / count
            p["rating_count"] = count
            self._store(
                "protocol_rating",
                rating_id,
                {
                    "protocol_id": protocol_id,
                    "user_id": viewer,
                    "rating": rating_val,
                    "rated_at": datetime.now(UTC).isoformat(),
                },
                user_id=viewer,
            )
            return p

        return self._mutate("shared_protocol", protocol_id, _apply)

    def get_user_library(self, user_id: str) -> list[dict[str, Any]]:
        """Return all protocols the user has shared (their own, not their downloads)."""
        return self._list_entities("shared_protocol", user_id=user_id, limit=None)

    # --- Group sessions ---

    def create_group_session(
        self, host_id: str, host_name: str, data: dict[str, Any]
    ) -> dict[str, Any]:
        """Create a group session hosted by ``host_id`` from ``data``."""
        sid = uuid.uuid4().hex[:16]
        rec = {
            "session_id": sid,
            "host_id": host_id,
            "host_name": host_name,
            "title": data.get("title", ""),
            "description": data.get("description", ""),
            "mode": data.get("mode", "guided"),
            "protocol": data.get("protocol", {}),
            "max_participants": data.get("max_participants", 10),
            "scheduled_time": data.get("scheduled_time", ""),
            "participants": [host_id],
            "messages": [],
            "status": "waiting",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("group_session", sid, rec, user_id=host_id)
        return rec

    def join_group_session(self, session_id: str, user_id: str) -> dict[str, Any] | None:
        """Atomically add a participant, rejecting closed or full sessions.

        Returns ``None`` when the session is absent, not accepting joins
        (status outside waiting/scheduled), or already at ``max_participants``.
        The capacity check and the append happen under one lock, so concurrent
        joins cannot push the roster past its limit. Re-joining an existing
        member is idempotent and never blocked by capacity.
        """

        def _apply(s: dict[str, Any]) -> dict[str, Any] | None:
            if s.get("status") not in ("waiting", "scheduled"):
                return None
            participants = s.setdefault("participants", [])
            if user_id not in participants:
                if len(participants) >= s.get("max_participants", 10):
                    return None
                participants.append(user_id)
            return s

        return self._mutate("group_session", session_id, _apply)

    def leave_group_session(self, session_id: str, user_id: str) -> dict[str, Any] | None:
        """Atomically remove a participant; ``None`` if the session is absent."""

        def _apply(s: dict[str, Any]) -> dict[str, Any]:
            participants = s.setdefault("participants", [])
            if user_id in participants:
                participants.remove(user_id)
            return s

        return self._mutate("group_session", session_id, _apply)

    def start_group_session(self, session_id: str, host_id: str) -> dict[str, Any] | None:
        """Start an open session as host. Ended sessions cannot restart."""

        def _apply(s: dict[str, Any]) -> dict[str, Any] | None:
            if s.get("host_id") != host_id or s.get("status") == "ended":
                return None
            s["status"] = "active"
            return s

        return self._mutate("group_session", session_id, _apply)

    def end_group_session(self, session_id: str, host_id: str) -> dict[str, Any] | None:
        """End a hosted session once. Retries preserve the first end time."""

        def _apply(s: dict[str, Any]) -> dict[str, Any] | None:
            if s.get("host_id") != host_id:
                return None
            if s.get("status") != "ended":
                s["status"] = "ended"
                s["ended_at"] = datetime.now(UTC).isoformat()
            return s

        return self._mutate("group_session", session_id, _apply)

    def send_message(
        self, session_id: str, user_id: str, user_name: str, content: str
    ) -> dict[str, Any] | None:
        """Atomically append a chat message; ``None`` if the caller may not post.

        Only a participant may post to an open session: the append is gated by a
        membership check on the live roster, so a caller who never joined cannot
        inject a message into another circle's transcript. A session that is
        absent and one the caller has not joined both yield ``None`` — the route
        turns that into the same 404, so membership is not an oracle over which
        session ids exist. Appending under the per-key lock guarantees concurrent
        messages from the participants all land instead of overwriting one
        another's transcript.
        """
        msg = {
            "message_id": uuid.uuid4().hex[:16],
            "user_id": user_id,
            "user_name": user_name,
            "content": content,
            "sent_at": datetime.now(UTC).isoformat(),
        }

        def _apply(s: dict[str, Any]) -> dict[str, Any] | None:
            if s.get("status") == "ended" or user_id not in s.get("participants", []):
                return None
            s.setdefault("messages", []).append(msg)
            return s

        result = self._mutate("group_session", session_id, _apply)
        return msg if result is not None else None

    def get_messages(self, session_id: str, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """Return the last ``limit`` messages, but only to a participant.

        A caller who is not a member of the session — and a session that does
        not exist — both yield an empty list, so a circle's transcript is
        readable only by those who joined it and a non-member cannot tell an
        existing session apart from a missing one (no existence oracle).
        Non-positive ``limit`` returns an empty list rather than the entire log.
        """
        if limit <= 0:
            return []
        s = self._load("group_session", session_id)
        if not s or user_id not in s.get("participants", []):
            return []
        raw_messages: list[dict[str, Any]] = s.get("messages", [])
        return [dict(m) for m in raw_messages[-limit:]]

    def list_active_sessions(self) -> list[dict[str, Any]]:
        """Return all stored group sessions currently marked active."""
        all_s = self._list_entities("group_session", limit=None)
        return [s for s in all_s if s.get("status") == "active"]

    def list_scheduled_sessions(self) -> list[dict[str, Any]]:
        """Return all stored group sessions in waiting or scheduled status."""
        all_s = self._list_entities("group_session", limit=None)
        return [s for s in all_s if s.get("status") in ("waiting", "scheduled")]

    # --- Challenges ---

    def create_challenge(self, creator_id: str, data: dict[str, Any]) -> dict[str, Any]:
        """Create a challenge from ``data``; by default a 7-day streak."""
        cid = uuid.uuid4().hex[:16]
        rec = {
            "challenge_id": cid,
            "creator_id": creator_id,
            "title": data.get("title", ""),
            "description": data.get("description", ""),
            "challenge_type": data.get("challenge_type", "streak"),
            "goal_value": data.get("goal_value", 7.0),
            "start_date": data.get("start_date", ""),
            "end_date": data.get("end_date", ""),
            "rewards": data.get("rewards", []),
            "participants": [],
            "status": "active",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("challenge", cid, rec, user_id=creator_id)
        return rec

    def join_challenge(self, challenge_id: str, user_id: str) -> dict[str, Any] | None:
        """Atomically add ``user_id`` to the challenge participants (idempotent)."""

        def _apply(c: dict[str, Any]) -> dict[str, Any]:
            participants = c.setdefault("participants", [])
            if user_id not in participants:
                participants.append(user_id)
            return c

        return self._mutate("challenge", challenge_id, _apply)

    def update_progress(
        self, challenge_id: str, user_id: str, value: float
    ) -> dict[str, Any] | None:
        """Atomically add a positive finite ``value`` to an enrolled participant's progress."""
        delta = _require_finite_number(value, name="value")
        if delta <= 0.0:
            raise ValueError("value must be positive")

        def _apply(c: dict[str, Any]) -> dict[str, Any] | None:
            if user_id not in c.get("participants", []):
                return None
            progress = c.setdefault("progress", {})
            progress[user_id] = progress.get(user_id, 0.0) + delta
            return c

        return self._mutate("challenge", challenge_id, _apply)

    def get_active_challenges(self) -> list[dict[str, Any]]:
        """Return all stored challenges currently marked active."""
        all_c = self._list_entities("challenge", limit=None)
        return [c for c in all_c if c.get("status") == "active"]

    def get_user_challenges(self, user_id: str) -> list[dict[str, Any]]:
        """Return all stored challenges the user has joined."""
        all_c = self._list_entities("challenge", limit=None)
        return [c for c in all_c if user_id in c.get("participants", [])]
