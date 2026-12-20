# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reward store
"""Persistence of rewards per account: progress, skill unlocks, challenges, leaderboard, friends.

Rows live in the shared ``GenericStore`` under the engine name ``"gamification"``, the name
the stored progress already carries. Entity types:

``progress`` (id and owner = account)
    XP, coins, earned achievement ids, unlocked skill nodes and the listening state of
    :mod:`fluctara.rewards.listening`. XP, coins, streaks, session counts and achievements
    change only through :meth:`RewardsStore.award_listening`, from server-measured session
    time; no request names an amount. A level or ``streak_days`` stored by earlier versions
    is ignored: the level is derived from XP and the streaks from the active days. A
    stored ``streak_best`` is ignored too, because earlier versions let clients raise it.
``leaderboard_entry`` (id and owner = account)
    The display name and opt-in time of an account that chose to appear on leaderboards.
``friend_request`` (owner = requester) and ``friend_request_received`` (owner = recipient)
    A request and the recipient's copy of it, both keyed by a digest of the ordered pair.
    The copy only lets the recipient find requests; a request counts while the requester's
    own row exists, so deleting an account's data withdraws its requests everywhere.
``challenge`` (no owner)
    Operator-created challenges with their participants' self-reported progress.

Rows of the retired shapes (``leaderboard`` values set by clients, one-way ``friend`` edges,
challenges without a window) are left in place and never read.

Every read-modify-write goes through :meth:`PersistentEngineMixin._mutate`, serialised per
entity within a process. Leaderboards read every opted-in account on each request, which
suits the current account count; a ranked index is the next step at larger scale.
"""

from __future__ import annotations

import copy
import hashlib
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any, cast

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.platform.account_time import TIME_ZONE_PREFERENCE, valid_time_zone
from fluctara.platform.user_store_provider import get_user_store
from fluctara.refusals import RequestRefusal
from fluctara.rewards.achievements import newly_earned
from fluctara.rewards.challenges import (
    ChallengeMetric,
    ChallengeType,
    challenge_view,
    is_current,
    is_open,
    new_challenge_record,
)
from fluctara.rewards.leaderboard import Participant, normalise_display_name, ranked_rows
from fluctara.rewards.levels import level_for_xp
from fluctara.rewards.listening import (
    MAX_REST_DAYS_PER_WEEK,
    Interval,
    apply_listening,
    current_streak,
    longest_streak,
    new_listening_state,
    reconcile_time_zone,
    resolve_time_zone,
    rest_days_in_iso_week,
)
from fluctara.rewards.listening import (
    record_rest_day as record_listening_rest_day,
)
from fluctara.rewards.skill_trees import unlock_refusal

MAX_PENDING_FRIEND_REQUESTS = 200
"""Most friend requests one account may hold, answered or not."""


class ChallengeClosedError(Exception):
    """The challenge window has not started or has ended."""


class ChallengeNotJoinedError(Exception):
    """The account records progress on a challenge it has not joined."""


class FriendRequestLimitError(Exception):
    """The account already holds :data:`MAX_PENDING_FRIEND_REQUESTS` requests."""


def _pair_key(from_id: str, to_id: str) -> str:
    """Return an unambiguous identifier for the ordered account pair."""
    return hashlib.sha256(f"{from_id}\x00{to_id}".encode()).hexdigest()


class RewardsStore(PersistentEngineMixin):
    """Rewards state of every account."""

    _engine_name = "gamification"

    def __init__(self, db: Session | None = None) -> None:
        """Bind to ``db``, or keep state in memory when no session is given."""
        self._init_persistent(db)

    @staticmethod
    def _now() -> datetime:
        """Return the current UTC time."""
        return datetime.now(UTC)

    # --- Progress ---

    @staticmethod
    def _default_progress(user_id: str) -> dict[str, Any]:
        """Return the progress record of an account that has earned nothing."""
        return {
            "user_id": user_id,
            "xp": 0,
            "coins": 0,
            "streak_days": 0,
            "streak_best": 0,
            "achievements": [],
            "skill_nodes_unlocked": [],
        }

    def _progress_record(self, user_id: str) -> dict[str, Any]:
        """Return the stored progress of ``user_id``, or the empty record."""
        return self._load("progress", user_id) or self._default_progress(user_id)

    @staticmethod
    def _saved_account_time_zone(user_id: str) -> str | None:
        """Return the validated IANA zone saved on the account profile, or ``None``."""
        user = get_user_store().get_user(user_id)
        preferences = getattr(user, "preferences", None) or {}
        zone = valid_time_zone(preferences.get(TIME_ZONE_PREFERENCE))
        return zone.key if zone is not None else None

    def _resolve_account_time_zone(self, user_id: str, record: dict[str, Any]) -> tuple[str, str]:
        """Return ``(iana_time_zone, source)`` for ``user_id`` without writing.

        Precedence:
        1. ``"rewards"`` — deliberate per-rewards override in ``record["streak_time_zone"]``.
        2. ``"account"`` — shared account ``time_zone`` preference from the user store.
        3. ``"schedule"`` — legacy audio schedule time zone when no account zone is saved.
        4. ``"default"`` — ``"UTC"``.
        """
        explicit = record.get("streak_time_zone")
        if isinstance(explicit, str) and explicit.strip():
            explicit_zone = valid_time_zone(explicit.strip())
            if explicit_zone is not None:
                return explicit_zone.key, "rewards"
        account_tz = self._saved_account_time_zone(user_id)
        if account_tz is not None:
            return account_tz, "account"
        if self._db is not None:
            from fluctara.scheduling.audio_schedule import AudioScheduleStore

            schedule_prefs = AudioScheduleStore(self._db).get(user_id)
            if schedule_prefs is not None and schedule_prefs.time_zone.strip():
                sched_zone = valid_time_zone(schedule_prefs.time_zone.strip())
                if sched_zone is not None:
                    return sched_zone.key, "schedule"
        return "UTC", "default"

    @staticmethod
    def _reconciled_listening(
        record: dict[str, Any], *, now: datetime, tz_name: str
    ) -> dict[str, Any]:
        """Return a read-only listening state reconciled to ``tz_name`` without mutating."""
        raw = record.get("listening")
        if not raw:
            return new_listening_state()
        view: dict[str, Any] = copy.deepcopy(raw)
        reconcile_time_zone(view, now=now, time_zone=tz_name)
        return view

    def _progress_view(self, record: dict[str, Any]) -> dict[str, Any]:
        """Return the published progress, with the level and streaks derived now.

        ``streak_days`` is the run of active local days (in the account's IANA time zone,
        bridged by recorded non-punitive rest days) ending today or yesterday;
        ``streak_best`` is the longest run the server recorded.
        """
        xp = int(record.get("xp", 0))
        now = self._now()
        tz_name, _ = self._resolve_account_time_zone(str(record["user_id"]), record)
        listening = self._reconciled_listening(record, now=now, tz_name=tz_name)
        return {
            "user_id": record["user_id"],
            "xp": xp,
            "level": level_for_xp(xp),
            "coins": int(record.get("coins", 0)),
            "streak_days": current_streak(listening, now, time_zone=tz_name),
            "streak_best": longest_streak(listening),
            "sessions_completed": int(listening["sessions_completed"]),
            "listening_minutes": int(float(listening["listening_seconds"]) // 60),
            "achievements": list(record.get("achievements", [])),
            "skill_nodes_unlocked": list(record.get("skill_nodes_unlocked", [])),
        }

    def streak_preferences(self, user_id: str) -> dict[str, Any]:
        """Return the account's local streak time zone, rest days, and weekly allowance."""
        record = self._progress_record(user_id)
        now = self._now()
        tz_name, source = self._resolve_account_time_zone(user_id, record)
        listening = self._reconciled_listening(record, now=now, tz_name=tz_name)
        today_local = now.astimezone(resolve_time_zone(tz_name)).date()
        rest_days = sorted(str(d) for d in listening.get("rest_days", []))
        return {
            "time_zone": tz_name,
            "time_zone_source": source,
            "account_time_zone": self._saved_account_time_zone(user_id),
            "current_local_day": today_local.isoformat(),
            "rest_days": rest_days[-30:],
            "rest_days_used_this_week": rest_days_in_iso_week(listening, today_local),
            "rest_days_per_week_limit": MAX_REST_DAYS_PER_WEEK,
            "streak_days": current_streak(listening, now, time_zone=tz_name),
            "streak_best": longest_streak(listening),
        }

    def set_streak_time_zone(self, user_id: str, time_zone: str | None) -> dict[str, Any]:
        """Persist a validated IANA override or clear it to follow the account time zone.

        Passing ``None`` removes any rewards-specific override so the account falls back to
        its shared account ``time_zone`` preference (then schedule, then ``UTC``). Retained
        48-hour listening intervals, recent daily cap buckets, active days, and rest markers
        are reconciled to the resulting zone while preserving earned XP, coins, and
        pre-window historical streaks.

        Parameters
        ----------
        user_id : str
            Account identifier used to scope the operation.
        time_zone : str | None
            Local time zone used for listening period boundaries.

        Returns
        -------
        dict[str, Any]
            Updated local day settings for streak accounting.

        Notes
        -----
        ``ValueError`` — If ``time_zone`` is not ``None`` and not a valid portable IANA
        time zone name.
        """
        zone = None if time_zone is None else resolve_time_zone(time_zone)
        now = self._now()

        def _apply(record: dict[str, Any]) -> dict[str, Any]:
            if zone is None:
                record.pop("streak_time_zone", None)
                effective_tz, _ = self._resolve_account_time_zone(user_id, record)
            else:
                record["streak_time_zone"] = zone.key
                effective_tz = zone.key
            listening = record.get("listening")
            if isinstance(listening, dict):
                reconcile_time_zone(listening, now=now, time_zone=effective_tz)
            record["updated_at"] = now.isoformat()
            return record

        self._mutate(
            "progress",
            user_id,
            _apply,
            user_id=user_id,
            create_default=lambda: self._default_progress(user_id),
        )
        return self.streak_preferences(user_id)

    def record_rest_day(self, user_id: str, *, day: date | None = None) -> dict[str, Any]:
        """Record a non-punitive rest/grace day for ``user_id`` without awarding XP or coins.

        Parameters
        ----------
        user_id : str
            Account identifier used to scope the operation.
        day : date | None
            Calendar day to credit as a rest day.

        Returns
        -------
        dict[str, Any]
            Recorded rest day and resulting streak state.

        Notes
        -----
        ``ValueError`` — If ``day`` lies outside ``[today - 1 day, today + 1 day]`` in
        the account's zone.

        ``RestDayLimitError`` — If the account already used
        :data:`MAX_REST_DAYS_PER_WEEK` rest days in that week.
        """
        now = self._now()
        recorded_holder: list[date] = []

        def _apply(record: dict[str, Any]) -> dict[str, Any]:
            tz_name, _ = self._resolve_account_time_zone(user_id, record)
            state = record.setdefault("listening", new_listening_state())
            recorded = record_listening_rest_day(state, now=now, day=day, time_zone=tz_name)
            recorded_holder.append(recorded)
            record["updated_at"] = now.isoformat()
            return record

        result = self._mutate(
            "progress",
            user_id,
            _apply,
            user_id=user_id,
            create_default=lambda: self._default_progress(user_id),
        )
        return {
            "rest_day": recorded_holder[0].isoformat(),
            "streak": self.streak_preferences(user_id),
            "progress": self._progress_view(cast(dict[str, Any], result)),
        }

    def progress(self, user_id: str) -> dict[str, Any]:
        """Return the progress of ``user_id`` without creating a record."""
        return self._progress_view(self._progress_record(user_id))

    def award_listening(
        self,
        user_id: str,
        *,
        receipt_id: str,
        receipt_created_at: datetime,
        intervals: list[Interval],
    ) -> dict[str, Any]:
        """Award ``user_id`` for the server-timed intervals of one session receipt.

        The intervals come from
        :func:`fluctara.rewards.listening.receipt_session_intervals`. Time already covered
        earns nothing, so repeating an award is harmless. Achievements whose server counts
        are met are earned in the same write, adding their XP and coins. Concurrent awards
        for one account are serialised by :meth:`PersistentEngineMixin._mutate` within a
        server process (production runs one); processes sharing a database are not
        serialised against each other.

        Parameters
        ----------
        user_id : str
            Account identifier used to scope the operation.
        receipt_id : str
            Receipt identifier used to recognise repeated submissions.
        receipt_created_at : datetime
            Creation time used to place the receipt in the accounting period.
        intervals : list[Interval]
            Listening periods to account for in this receipt.

        Returns
        -------
        dict[str, Any]
            ``new_seconds``, ``xp`` and ``coins`` added (achievement rewards included),
            ``session_counted``, ``achievements_earned`` (ids) and the resulting
            ``progress``.

        Notes
        -----
        ``ClaimWindowClosedError`` — If the receipt was created outside the claim
        window.

        ``ListeningLimitError`` — If the account's covered intervals would exceed their
        bound.
        """
        now = self._now()
        outcome: dict[str, Any] = {}

        def _apply(record: dict[str, Any]) -> dict[str, Any]:
            state = record.setdefault("listening", new_listening_state())
            tz_name, _ = self._resolve_account_time_zone(user_id, record)
            award = apply_listening(
                state,
                receipt_id=receipt_id,
                receipt_created_at=receipt_created_at,
                intervals=intervals,
                now=now,
                time_zone=tz_name,
            )
            earned = newly_earned(
                record.get("achievements", []),
                {
                    "sessions": int(state["sessions_completed"]),
                    "streak": longest_streak(state),
                },
            )
            xp = award.xp + sum(a.xp_reward for a in earned)
            coins = award.coins + sum(a.coin_reward for a in earned)
            record["xp"] = int(record.get("xp", 0)) + xp
            record["coins"] = int(record.get("coins", 0)) + coins
            record["achievements"] = [*record.get("achievements", []), *(a.id for a in earned)]
            record["updated_at"] = now.isoformat()
            outcome.update(
                new_seconds=award.new_seconds,
                xp=xp,
                coins=coins,
                session_counted=award.session_counted,
                achievements_earned=[a.id for a in earned],
            )
            return record

        result = self._mutate(
            "progress",
            user_id,
            _apply,
            user_id=user_id,
            create_default=lambda: self._default_progress(user_id),
        )
        # A default is always created and _apply never aborts, so a record is returned.
        return {**outcome, "progress": self._progress_view(cast(dict[str, Any], result))}

    def unlock_skill_node(self, user_id: str, node_id: str) -> dict[str, Any]:
        """Unlock ``node_id`` for ``user_id`` when the unlock rule allows it.

        Parameters
        ----------
        user_id : str
            Account identifier used to scope the operation.
        node_id : str
            Skill node whose prerequisites are checked.

        Returns
        -------
        dict[str, Any]
            ``{"unlocked": True, "node_id": ..., "progress": ...}`` on success, otherwise
            ``{"unlocked": False, ...}`` with the refusal from
            :func:`fluctara.rewards.skill_trees.unlock_refusal`; nothing is written then.

        Notes
        -----
        ``KeyError`` — If ``node_id`` is not a catalogue node.
        """
        refusal: dict[str, Any] = {}

        def _apply(record: dict[str, Any]) -> dict[str, Any] | None:
            unlocked = list(record.get("skill_nodes_unlocked", []))
            reason = unlock_refusal(node_id, int(record.get("xp", 0)), unlocked)
            if reason is not None:
                refusal.update(reason)
                return None
            record["skill_nodes_unlocked"] = [*unlocked, node_id]
            record["updated_at"] = self._now().isoformat()
            return record

        result = self._mutate(
            "progress",
            user_id,
            _apply,
            user_id=user_id,
            create_default=lambda: self._default_progress(user_id),
        )
        if result is None:
            return {"unlocked": False, **refusal}
        return {"unlocked": True, "node_id": node_id, "progress": self._progress_view(result)}

    # --- Challenges ---

    def create_challenge(
        self,
        *,
        name: str,
        description: str,
        challenge_type: ChallengeType,
        metric: ChallengeMetric,
        target: int,
        duration_days: int,
        created_by: str,
    ) -> dict[str, Any]:
        """Store a challenge that opens now and return the creator's view of it."""
        now = self._now()
        record = new_challenge_record(
            uuid.uuid4().hex,
            name=name,
            description=description,
            challenge_type=challenge_type,
            metric=metric,
            target=target,
            duration_days=duration_days,
            created_by=created_by,
            now=now,
        )
        self._store("challenge", record["challenge_id"], record)
        return challenge_view(record, created_by, now)

    def open_challenges(self, caller_id: str) -> list[dict[str, Any]]:
        """Return the challenges open now, as ``caller_id`` sees them, soonest ending first."""
        now = self._now()
        records = [
            r
            for r in self._list_entities("challenge", limit=None)
            if is_current(r) and is_open(r, now)
        ]
        records.sort(key=lambda r: r["ends_at"])
        return [challenge_view(r, caller_id, now) for r in records]

    def challenge(self, challenge_id: str, caller_id: str) -> dict[str, Any]:
        """Return one challenge as ``caller_id`` sees it.

        Parameters
        ----------
        challenge_id : str
            Identifier of the challenge being accessed.
        caller_id : str
            Account requesting access to the challenge.

        Returns
        -------
        dict[str, Any]
            Challenge view available to the caller.

        Raises
        ------
        KeyError
            If no current-shape challenge has ``challenge_id``.
        """
        record = self._load("challenge", challenge_id)
        if record is None or not is_current(record):
            raise KeyError(challenge_id)
        return challenge_view(record, caller_id, self._now())

    def _participate(
        self,
        challenge_id: str,
        user_id: str,
        change: Callable[[dict[str, Any], datetime], None],
    ) -> dict[str, Any]:
        """Apply ``change`` to the participant map of an open challenge and return the view.

        ``change`` receives the participant map and the current time and mutates the map.

        Parameters
        ----------
        challenge_id : str
            Identifier of the challenge being accessed.
        user_id : str
            Account identifier used to scope the operation.
        change : Callable[[dict[str, Any], datetime], None]
            Mutation to apply to the participant's progress.

        Returns
        -------
        dict[str, Any]
            Participant state after the requested change.

        Raises
        ------
        KeyError
            If no current-shape challenge has ``challenge_id``.

        Notes
        -----
        ``ChallengeClosedError`` — If the challenge is not open now.
        """
        now = self._now()

        def _apply(record: dict[str, Any]) -> dict[str, Any]:
            if not is_current(record):
                raise KeyError(challenge_id)
            if not is_open(record, now):
                raise ChallengeClosedError(challenge_id)
            change(record["participants"], now)
            return record

        result = self._mutate("challenge", challenge_id, _apply)
        if result is None:
            raise KeyError(challenge_id)
        return challenge_view(result, user_id, now)

    def join_challenge(self, challenge_id: str, user_id: str) -> dict[str, Any]:
        """Add ``user_id`` to an open challenge; joining twice changes nothing.

        Parameters
        ----------
        challenge_id : str
            Identifier of the challenge being accessed.
        user_id : str
            Account identifier used to scope the operation.

        Returns
        -------
        dict[str, Any]
            Participation details for the joined challenge.

        Notes
        -----
        ``KeyError`` — If no current-shape challenge has ``challenge_id``.

        ``ChallengeClosedError`` — If the challenge is not open now.
        """

        def _join(participants: dict[str, Any], now: datetime) -> None:
            participants.setdefault(user_id, {"joined_at": now.isoformat(), "progress": 0.0})

        return self._participate(challenge_id, user_id, _join)

    def record_challenge_progress(
        self, challenge_id: str, user_id: str, amount: float
    ) -> dict[str, Any]:
        """Add ``amount`` to the self-reported progress of ``user_id`` on an open challenge.

        Parameters
        ----------
        challenge_id : str
            Identifier of the challenge being accessed.
        user_id : str
            Account identifier used to scope the operation.
        amount : float
            Increment to the participant's challenge progress.

        Returns
        -------
        dict[str, Any]
            Updated progress after applying the increment.

        Notes
        -----
        ``KeyError`` — If no current-shape challenge has ``challenge_id``.

        ``ChallengeClosedError`` — If the challenge is not open now.

        ``ChallengeNotJoinedError`` — If ``user_id`` has not joined the challenge.
        """

        def _add(participants: dict[str, Any], now: datetime) -> None:
            entry = participants.get(user_id)
            if entry is None:
                raise ChallengeNotJoinedError(challenge_id)
            entry["progress"] = float(entry["progress"]) + amount
            entry["updated_at"] = now.isoformat()

        return self._participate(challenge_id, user_id, _add)

    # --- Leaderboard ---

    def leaderboard_participation(self, user_id: str) -> dict[str, Any]:
        """Return whether ``user_id`` appears on leaderboards, and under which name."""
        entry = self._load("leaderboard_entry", user_id)
        return {
            "participating": entry is not None,
            "display_name": None if entry is None else entry["display_name"],
            "joined_at": None if entry is None else entry["joined_at"],
        }

    def join_leaderboard(self, user_id: str, display_name: str) -> dict[str, Any]:
        """Opt ``user_id`` in under ``display_name``, or rename; the opt-in time is kept.

        Parameters
        ----------
        user_id : str
            Account identifier used to scope the operation.
        display_name : str
            Name shown to other users.

        Returns
        -------
        dict[str, Any]
            Leaderboard entry for the account.

        Notes
        -----
        ``ValueError`` — If ``display_name`` breaks the display-name policy.
        """
        name = normalise_display_name(display_name)

        def _apply(entry: dict[str, Any]) -> dict[str, Any]:
            entry["display_name"] = name
            return entry

        self._mutate(
            "leaderboard_entry",
            user_id,
            _apply,
            user_id=user_id,
            create_default=lambda: {"user_id": user_id, "joined_at": self._now().isoformat()},
        )
        return self.leaderboard_participation(user_id)

    def leave_leaderboard(self, user_id: str) -> dict[str, Any]:
        """Remove ``user_id`` from leaderboards; leaving twice changes nothing."""
        self._delete_owned("leaderboard_entry", user_id, user_id)
        return self.leaderboard_participation(user_id)

    def _ranked(self, caller_id: str, members: set[str] | None) -> list[dict[str, Any]]:
        """Rank opted-in accounts, restricted to ``members`` when given."""
        entries = [
            e
            for e in self._list_entities("leaderboard_entry", limit=None)
            if members is None or e["user_id"] in members
        ]
        ids = {e["user_id"] for e in entries}
        xp_by_account = {
            p["user_id"]: int(p.get("xp", 0))
            for p in self._list_entities("progress", limit=None)
            if p["user_id"] in ids
        }
        participants = [
            Participant(
                user_id=e["user_id"],
                display_name=e["display_name"],
                total_xp=xp_by_account.get(e["user_id"], 0),
                joined_at=e["joined_at"],
            )
            for e in entries
        ]
        return ranked_rows(participants, caller_id)

    def global_leaderboard(self, caller_id: str, limit: int, offset: int) -> dict[str, Any]:
        """Return one page of the leaderboard of every opted-in account.

        ``you`` is the caller's own row wherever it ranks, or ``None`` when not opted in.
        """
        rows = self._ranked(caller_id, None)
        return {
            "leaderboard": rows[offset : offset + limit],
            "total": len(rows),
            "you": next((r for r in rows if r["is_you"]), None),
        }

    def friends_leaderboard(self, caller_id: str) -> dict[str, Any]:
        """Return the leaderboard of the caller and its friends, opted-in accounts only."""
        members = set(self.friends(caller_id)["friends"]) | {caller_id}
        return {"leaderboard": self._ranked(caller_id, members)}

    # --- Friends ---

    def friends(self, user_id: str) -> dict[str, list[str]]:
        """Return the accounts related to ``user_id``.

        ``friends`` asked each other; ``requested`` were asked by ``user_id`` only;
        ``incoming`` asked ``user_id`` only. Each list is sorted.
        """
        asked = {
            r["to_id"] for r in self._list_entities("friend_request", user_id=user_id, limit=None)
        }
        asking = {
            copy["from_id"]
            for copy in self._list_entities("friend_request_received", user_id=user_id, limit=None)
            if self._load("friend_request", _pair_key(copy["from_id"], user_id)) is not None
        }
        return {
            "friends": sorted(asked & asking),
            "requested": sorted(asked - asking),
            "incoming": sorted(asking - asked),
        }

    def are_friends(self, first: str, second: str) -> bool:
        """Whether the two accounts are friends: each asked the other, as :meth:`friends` lists.

        Two key reads instead of listing either account's requests, so a caller can ask it
        per record. An account is never its own friend.
        """
        if not first or not second or first == second:
            return False
        return (
            self._load("friend_request", _pair_key(first, second)) is not None
            and self._load("friend_request", _pair_key(second, first)) is not None
        )

    def request_friend(self, user_id: str, friend_id: str) -> dict[str, str]:
        """Ask ``friend_id`` for friendship, or accept its request; asking twice changes nothing.

        Parameters
        ----------
        user_id : str
            Account identifier used to scope the operation.
        friend_id : str
            Account to receive the friendship request.

        Returns
        -------
        dict[str, str]
            ``{"friend_id": ..., "status": "friends"}`` when ``friend_id`` had asked too,
            otherwise ``"requested"``.

        Raises
        ------
        RequestRefusal
            If ``friend_id`` is ``user_id``.
        FriendRequestLimitError
            If a new request would exceed :data:`MAX_PENDING_FRIEND_REQUESTS`.
        """
        if friend_id == user_id:
            raise RequestRefusal("an account cannot befriend itself")
        key = _pair_key(user_id, friend_id)
        if self._load("friend_request", key) is None:
            if (
                self._count_entities("friend_request", user_id=user_id)
                >= MAX_PENDING_FRIEND_REQUESTS
            ):
                raise FriendRequestLimitError(user_id)
            requested_at = self._now().isoformat()
            self._store(
                "friend_request",
                key,
                {"from_id": user_id, "to_id": friend_id, "requested_at": requested_at},
                user_id=user_id,
            )
            self._store(
                "friend_request_received",
                _pair_key(friend_id, user_id),
                {"from_id": user_id, "to_id": friend_id, "requested_at": requested_at},
                user_id=friend_id,
            )
        answered = self._load("friend_request", _pair_key(friend_id, user_id)) is not None
        return {"friend_id": friend_id, "status": "friends" if answered else "requested"}

    def remove_friend(self, user_id: str, friend_id: str) -> dict[str, list[str]]:
        """End a friendship, withdraw a request or decline one, then return :meth:`friends`.

        Ending a friendship also takes back the group-room invitations between the two.
        """
        self._delete_owned("friend_request", _pair_key(user_id, friend_id), user_id)
        self._delete_owned("friend_request_received", _pair_key(friend_id, user_id), friend_id)
        self._delete_owned("friend_request", _pair_key(friend_id, user_id), friend_id)
        self._delete_owned("friend_request_received", _pair_key(user_id, friend_id), user_id)
        if self._db is not None:
            # Ending a friendship takes back the group-room invitations between the two.
            from fluctara.sessions.group import GroupRoomManager

            GroupRoomManager(self._db).revoke_invitations_between(user_id, friend_id)
        return self.friends(user_id)
