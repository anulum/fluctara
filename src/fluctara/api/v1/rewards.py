# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Rewards routes
"""REST routes for rewards under ``/api/v1/gamification`` (the path the app calls).

Progress, levels, achievements and skill trees are read from what the server holds; no
route lets a client add XP, coins, streak days or achievements, or name a balance. XP,
coins, streaks, session counts and achievements are earned only through
``POST /sessions/{history_id}/award``, from the server receive times on the session's
delivery receipt (rules in :mod:`fluctara.rewards.listening`). The
leaderboard lists only accounts that opted in with a display name and never publishes an
account identifier. Friendship needs both accounts to ask. Challenges are created by
operators; participants record their own progress, which earns no reward.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.delivery import get_delivery_store
from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.db.deps import Session, get_db
from fluctara.evidence.delivery import DeliveryReceiptStore
from fluctara.history.store import HistoryNotFoundError, SessionHistoryStore
from fluctara.refusals import refusal_detail
from fluctara.rewards.achievements import (
    AchievementCategory,
    AchievementRarity,
    achievement_catalogue,
    achievements_for_account,
)
from fluctara.rewards.challenges import (
    CHALLENGE_TEMPLATES,
    MAX_DURATION_DAYS,
    MAX_PROGRESS_STEP,
    MAX_TARGET,
    ChallengeMetric,
    ChallengeType,
)
from fluctara.rewards.levels import level_thresholds
from fluctara.rewards.listening import (
    CLAIM_WINDOW,
    ClaimWindowClosedError,
    ListeningLimitError,
    RestDayLimitError,
    parse_server_time,
    receipt_session_intervals,
)
from fluctara.rewards.skill_trees import SkillTree, tree_for_account
from fluctara.rewards.store import (
    ChallengeClosedError,
    ChallengeNotJoinedError,
    FriendRequestLimitError,
    RewardsStore,
)

router = APIRouter(
    prefix="/api/v1/gamification",
    tags=["gamification"],
    dependencies=[Depends(get_current_user_id)],
)

UserId = Annotated[str, Depends(get_current_user_id)]
ChallengeId = Annotated[str, Path(min_length=1, max_length=64)]
HistoryId = Annotated[str, Path(min_length=1, max_length=128)]
Database = Annotated[Session, Depends(get_db)]
DeliveryStore = Annotated[DeliveryReceiptStore, Depends(get_delivery_store)]


def _store(db: Session = Depends(get_db)) -> RewardsStore:
    """Return the rewards store bound to the request's database session."""
    return RewardsStore(db=db)


Store = Annotated[RewardsStore, Depends(_store)]


class _Body(BaseModel):
    """Request body that refuses unknown fields."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class UnlockNodeRequest(_Body):
    """Skill node to unlock."""

    node_id: str = Field(min_length=1, max_length=64)


class ChallengeGoal(_Body):
    """What a challenge counts and how much of it completes the challenge."""

    metric: ChallengeMetric
    target: int = Field(ge=1, le=MAX_TARGET)


class CreateChallengeRequest(_Body):
    """A challenge that opens when it is created."""

    name: str = Field(min_length=1, max_length=80)
    description: str = Field("", max_length=500)
    type: ChallengeType = ChallengeType.WEEKLY
    goal: ChallengeGoal
    duration_days: int = Field(7, ge=1, le=MAX_DURATION_DAYS)


class ChallengeProgressRequest(_Body):
    """Self-reported amount to add to the caller's challenge progress."""

    model_config = ConfigDict(allow_inf_nan=False)
    amount: float = Field(gt=0, le=MAX_PROGRESS_STEP)


class LeaderboardParticipationRequest(_Body):
    """Display name to appear under; the display-name policy is applied on write."""

    display_name: str = Field(min_length=1, max_length=256)


class FriendRequest(_Body):
    """Account to ask for friendship, or whose request to accept."""

    friend_id: str = Field(min_length=1, max_length=128)


class StreakSettingsRequest(_Body):
    """IANA time zone override for local streaks, or ``null`` to follow the account zone."""

    time_zone: str | None = Field(default=None, min_length=1, max_length=64)


class RestDayRequest(_Body):
    """Optional local calendar date (``YYYY-MM-DD``) to mark as a non-punitive rest day."""

    day: str | None = Field(default=None, min_length=10, max_length=10)


# --- Progress and levels ---


@router.get("/progress")
def get_progress(user_id: UserId, store: Store) -> dict[str, Any]:
    """Return the caller's XP, level, coins, streaks, achievements and skill nodes."""
    return store.progress(user_id)


@router.get("/levels")
def get_levels() -> dict[str, Any]:
    """Return the level curve: cumulative XP per level and the span to the next."""
    return {"levels": [asdict(t) for t in level_thresholds()]}


@router.get("/summary")
def get_summary(user_id: UserId, store: Store) -> dict[str, Any]:
    """Return the caller's progress with the number of achievements earned."""
    progress = store.progress(user_id)
    return {
        "user_id": user_id,
        "progress": progress,
        "achievements_count": len(progress["achievements"]),
    }


# --- Streak time zone & non-punitive rest days ---


@router.get("/streak/settings")
def get_streak_settings(user_id: UserId, store: Store) -> dict[str, Any]:
    """Return the caller's streak IANA time zone, rest days, and weekly rest-day allowance."""
    return store.streak_preferences(user_id)


@router.put("/streak/settings")
def set_streak_settings(
    req: StreakSettingsRequest, user_id: UserId, store: Store
) -> dict[str, Any]:
    """Persist a validated IANA override or clear it (`null`) to follow the account time zone."""
    try:
        return store.set_streak_time_zone(user_id, req.time_zone)
    except ValueError as exc:
        raise HTTPException(422, refusal_detail(exc, "Invalid time zone")) from None


@router.post("/streak/rest-day")
def record_streak_rest_day(req: RestDayRequest, user_id: UserId, store: Store) -> dict[str, Any]:
    """Record a non-punitive rest/grace day that preserves streak continuity without adding XP."""
    parsed_day: date | None = None
    if req.day is not None:
        try:
            parsed_day = date.fromisoformat(req.day)
        except ValueError:
            raise HTTPException(422, "day must be an ISO calendar date YYYY-MM-DD") from None
    try:
        return store.record_rest_day(user_id, day=parsed_day)
    except ValueError as exc:
        raise HTTPException(422, refusal_detail(exc, "Invalid rest day")) from None
    except RestDayLimitError as exc:
        raise HTTPException(409, str(exc)) from None


# --- Session awards ---


@router.post("/sessions/{history_id}/award")
def award_session(
    history_id: HistoryId,
    user_id: UserId,
    store: Store,
    db: Database,
    delivery: DeliveryStore,
) -> dict[str, Any]:
    """Award the caller for the server-timed time of one of its recorded sessions.

    The session is the caller's session-history record; its delivery receipt must verify.
    Time is taken only from the receipt's server receive times and capped at the compiled
    duration; time an earlier award covered earns nothing, so calling again after more
    playback adds only the new time. 404 when the record or receipt is not the caller's,
    409 when the receipt fails verification, is older than the claim window, or the
    account's covered intervals are at their bound.
    """
    history = SessionHistoryStore(db)
    try:
        snapshot = history.snapshot(history.get(user_id, history_id))
    except HistoryNotFoundError:
        raise HTTPException(404, "Session history not found") from None
    receipt = delivery.get_receipt(user_id, snapshot.receipt_id)
    integrity = delivery.verify_integrity(user_id, snapshot.receipt_id)
    if receipt is None or integrity is None:
        raise HTTPException(404, "Delivery receipt not found")
    if not integrity.valid:
        raise HTTPException(409, "Delivery receipt integrity failed")
    try:
        return store.award_listening(
            user_id,
            receipt_id=snapshot.receipt_id,
            receipt_created_at=parse_server_time(receipt["created_at"]),
            intervals=receipt_session_intervals(receipt["events"], snapshot.result.duration_ns),
        )
    except ClaimWindowClosedError:
        hours = int(CLAIM_WINDOW.total_seconds() // 3600)
        raise HTTPException(
            409, f"Sessions can be awarded within {hours} hours of starting them"
        ) from None
    except ListeningLimitError:
        raise HTTPException(409, "Too many separate session intervals to award") from None


# --- Achievements ---


@router.get("/achievements/all")
def get_all_achievements(include_hidden: bool = False) -> dict[str, Any]:
    """Return the achievement catalogue."""
    return {"achievements": achievement_catalogue(include_hidden=include_hidden)}


@router.get("/achievements/user")
def get_user_achievements(user_id: UserId, store: Store) -> dict[str, Any]:
    """Return the catalogue as the caller sees it, each entry flagged ``earned``."""
    return {"achievements": achievements_for_account(store.progress(user_id)["achievements"])}


@router.get("/achievements/categories")
def get_achievement_categories() -> dict[str, Any]:
    """Return the achievement categories."""
    return {"categories": [{"id": c.value, "name": c.name} for c in AchievementCategory]}


@router.get("/achievements/rarities")
def get_achievement_rarities() -> dict[str, Any]:
    """Return the achievement rarities."""
    return {"rarities": [{"id": r.value, "name": r.name} for r in AchievementRarity]}


# --- Skill trees ---


@router.get("/skill-trees")
def list_skill_trees() -> dict[str, Any]:
    """Return the skill trees."""
    return {"trees": [{"id": t.value, "name": t.name} for t in SkillTree]}


@router.get("/skill-trees/{tree}")
def get_skill_tree(tree: str, user_id: UserId, store: Store) -> dict[str, Any]:
    """Return one tree's nodes flagged ``unlocked`` and ``available`` for the caller."""
    try:
        skill_tree = SkillTree(tree)
    except ValueError:
        raise HTTPException(404, f"Skill tree '{tree}' not found") from None
    unlocked = store.progress(user_id)["skill_nodes_unlocked"]
    return {"tree": skill_tree.value, "nodes": tree_for_account(skill_tree, unlocked)}


@router.post("/skill-trees/unlock")
def unlock_skill_node(req: UnlockNodeRequest, user_id: UserId, store: Store) -> dict[str, Any]:
    """Unlock a node; 409 carries the refusal when level, XP or prerequisites fall short."""
    try:
        outcome = store.unlock_skill_node(user_id, req.node_id)
    except KeyError:
        raise HTTPException(404, f"Skill node '{req.node_id}' not found") from None
    if not outcome["unlocked"]:
        raise HTTPException(409, outcome)
    return outcome


# --- Challenges ---


@router.post("/challenges/create", status_code=201)
def create_challenge(
    req: CreateChallengeRequest,
    store: Store,
    operator_id: str = Depends(require_operator),
) -> dict[str, Any]:
    """Create a challenge (operators only)."""
    return store.create_challenge(
        name=req.name,
        description=req.description,
        challenge_type=req.type,
        metric=req.goal.metric,
        target=req.goal.target,
        duration_days=req.duration_days,
        created_by=operator_id,
    )


@router.get("/challenges/active")
def list_active_challenges(user_id: UserId, store: Store) -> dict[str, Any]:
    """Return the challenges open now."""
    return {"challenges": store.open_challenges(user_id)}


@router.get("/challenges/templates")
def get_challenge_templates() -> dict[str, Any]:
    """Return ready-made bodies for ``POST /challenges/create``."""
    return {"templates": list(CHALLENGE_TEMPLATES)}


@router.get("/challenges/{challenge_id}")
def get_challenge(challenge_id: ChallengeId, user_id: UserId, store: Store) -> dict[str, Any]:
    """Return one challenge as the caller sees it."""
    try:
        return store.challenge(challenge_id, user_id)
    except KeyError:
        raise HTTPException(404, "Challenge not found") from None


def _challenge_errors(exc: Exception) -> HTTPException:
    """Map a challenge store error to its HTTP answer."""
    if isinstance(exc, ChallengeClosedError):
        return HTTPException(409, "Challenge is not open")
    if isinstance(exc, ChallengeNotJoinedError):
        return HTTPException(409, "Join the challenge before recording progress")
    return HTTPException(404, "Challenge not found")


@router.post("/challenges/{challenge_id}/join")
def join_challenge(challenge_id: ChallengeId, user_id: UserId, store: Store) -> dict[str, Any]:
    """Join an open challenge."""
    try:
        return store.join_challenge(challenge_id, user_id)
    except (KeyError, ChallengeClosedError) as exc:
        raise _challenge_errors(exc) from None


@router.post("/challenges/{challenge_id}/progress")
def record_challenge_progress(
    challenge_id: ChallengeId,
    req: ChallengeProgressRequest,
    user_id: UserId,
    store: Store,
) -> dict[str, Any]:
    """Add self-reported progress to a joined, open challenge."""
    try:
        return store.record_challenge_progress(challenge_id, user_id, req.amount)
    except (KeyError, ChallengeClosedError, ChallengeNotJoinedError) as exc:
        raise _challenge_errors(exc) from None


# --- Leaderboard ---


@router.get("/leaderboard/global")
def get_global_leaderboard(
    user_id: UserId,
    store: Store,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> dict[str, Any]:
    """Return one page of the opted-in leaderboard and the caller's own row."""
    return store.global_leaderboard(user_id, limit, offset)


@router.get("/leaderboard/participation")
def get_leaderboard_participation(user_id: UserId, store: Store) -> dict[str, Any]:
    """Return whether the caller appears on leaderboards, and under which name."""
    return store.leaderboard_participation(user_id)


@router.put("/leaderboard/participation")
def join_leaderboard(
    req: LeaderboardParticipationRequest, user_id: UserId, store: Store
) -> dict[str, Any]:
    """Appear on leaderboards under a display name, or change it."""
    try:
        return store.join_leaderboard(user_id, req.display_name)
    except ValueError as exc:
        raise HTTPException(422, refusal_detail(exc, "Invalid display name")) from None


@router.delete("/leaderboard/participation")
def leave_leaderboard(user_id: UserId, store: Store) -> dict[str, Any]:
    """Stop appearing on leaderboards."""
    return store.leave_leaderboard(user_id)


@router.get("/leaderboard/friends")
def get_friends_leaderboard(user_id: UserId, store: Store) -> dict[str, Any]:
    """Return the leaderboard of the caller and its friends who opted in."""
    return store.friends_leaderboard(user_id)


# --- Friends ---


@router.get("/friends")
def get_friends(user_id: UserId, store: Store) -> dict[str, Any]:
    """Return the caller's friends, requests it sent and requests it received."""
    return store.friends(user_id)


@router.post("/friends")
def request_friend(req: FriendRequest, user_id: UserId, store: Store) -> dict[str, Any]:
    """Ask an account for friendship, or accept its request."""
    try:
        return store.request_friend(user_id, req.friend_id)
    except ValueError as exc:
        raise HTTPException(422, refusal_detail(exc, "Invalid friend request")) from None
    except FriendRequestLimitError:
        raise HTTPException(409, "Friend request limit reached") from None


@router.delete("/friends/{friend_id}")
def remove_friend(
    friend_id: Annotated[str, Path(min_length=1, max_length=128)],
    user_id: UserId,
    store: Store,
) -> dict[str, Any]:
    """End a friendship, withdraw a request or decline one."""
    return store.remove_friend(user_id, friend_id)
