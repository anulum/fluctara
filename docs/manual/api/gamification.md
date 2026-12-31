# Rewards

**Module:** `src/fluctara/api/v1/rewards.py` **Prefix:** `/api/v1/gamification`

Levels, XP, coins, streaks, achievements, skill trees, challenges, the opt-in leaderboard and friendships. The prefix keeps the path the app already calls. All endpoints require authentication (`Authorization: Bearer <token>`) and act on the account in the token. State is persisted by `RewardsStore` (`src/fluctara/rewards/store.py`).

## Integrity rules

- **No request names an amount.** XP, coins, streak days, session counts and earned achievements are written only by the server, from the server receive times on a session's delivery receipt (see [Session awards](#session-awards)). No route adds XP or coins, extends a streak, evaluates achievements from client statistics, or accepts a coin balance.
- **No partner rewards or purchases.** There are no partner offers, vouchers or coin purchases. Partner rewards will exist only through a partner programme with signed agreements.
- **The leaderboard is opt-in and anonymous.** An account appears only after it chooses a display name. Rows carry the display name, the XP the server holds, the level derived from it and whether the row is the caller's; never an account identifier.
- **Friendship needs both accounts.** A request is pending until the other account asks too.
- **Operators create challenges.** Participants record their own progress, which is labelled `self_reported` and credits no reward.

The routes `POST /xp/add`, `/coins/add`, `/streak/update`, `/achievements/check`, `/leaderboard/update`, `GET /rewards/unlockables`, `POST /rewards/purchase/{id}`, `GET /rewards/partners` and `POST /rewards/redeem/{id}` were removed: they let an account award itself or trusted a named balance, and no real unlockable or partner reward stood behind the reward routes.

## Progress & Levels

| Method | Path        | Description                                                                                                                                                                                  |
|--------|-------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/progress` | The caller's `xp`, `level`, `coins`, `streak_days`, `streak_best`, `sessions_completed`, `listening_minutes`, earned `achievements` and `skill_nodes_unlocked`. Reading creates no record. The level is derived from XP and the streaks from the active days. |
| GET    | `/levels`   | The level curve: for each of the 20 levels `level`, `xp_required` (cumulative) and `xp_to_next` (XP between this level and the next; `0` at level 20).                                     |
| GET    | `/summary`  | `user_id`, the `progress` object above and `achievements_count`.                                                                                                                             |

Levels are reached at 0, 100, 250, 500, 1000, 1750, 2750, 4000, 5500, 7500, 10000, 13500, 18000, 23500, 30000, 38000, 47000, 57000, 68000 and 80000 XP (`src/fluctara/rewards/levels.py`).

## Session awards

| Method | Path                               | Description |
|--------|------------------------------------|-------------|
| POST   | `/sessions/{history_id}/award`     | Award the caller for one of its session-history records. Returns `new_seconds`, `xp` and `coins` added (achievement rewards included), `session_counted`, `achievements_earned` and the resulting `progress`. 404 when the record or its receipt is not the caller's; 409 when the receipt fails integrity verification, was created more than 48 hours ago, or the account holds 2880 separate covered intervals. |

How the time is measured (`src/fluctara/rewards/listening.py`):

- Only the server's `received_at` on the receipt's observed `delivered` and `stopped` checkpoints from an executor or device count; the client's `observed_at` does not. Per channel a `delivered` opens an interval and the next `stopped` closes it; an interval never closed counts nothing. Channels are merged, and the total is capped at the compiled session's `duration_ns`.
- This is the time between two reports the server received, not proof of listening. Time an earlier award already covered earns nothing again, so repeated or overlapping sessions count once, and calling the route again after more playback adds only the new time.
- Each whole minute earns 10 XP and each 5 minutes one coin, up to 4 hours of covered time per local calendar day in the account's resolved IANA time zone. Precedence is: deliberate rewards override (`streak_time_zone`) -> shared account `time_zone` preference (`PATCH /api/v1/auth/preferences`) -> audio schedule time zone -> `UTC`.
- A session counts as completed once its own newly covered time reaches 60 seconds. A local calendar day with at least 60 covered seconds is an active day; `streak_days` is the count of server-measured active days up to today in the resolved zone ending today or yesterday (optionally bridged by up to 2 non-punitive rest days per ISO week without adding XP, coins, or active-day counts), and `streak_best` is the longest run.
- `GET /streak/settings` reads the account's resolved IANA time zone, its `time_zone_source` (`rewards`, `account`, `schedule`, or `default`), `account_time_zone`, `current_local_day`, recorded rest days, and weekly allowance; `PUT /streak/settings` persists a validated portable IANA `time_zone` override (or clears it with `{"time_zone": null}` to follow the account time zone) and reconciles retained 48-hour intervals, daily cap buckets, active days, and out-of-window rest markers to the new zone while preserving earned XP, coins, session counts, and pre-window historical streaks; `POST /streak/rest-day` records a non-punitive rest day (`day`: optional `YYYY-MM-DD` for yesterday grace, today, or tomorrow planned in the resolved zone; `409` once 2 rest days are used in that ISO week).
- Achievements whose requirement names `sessions` or `streak` are earned in the same write. The others (focus minutes, protocol variety, sleep sessions, connected devices, completed challenges, early sign-up) have no server-side count yet and are listed with `evaluated: false`.

These numbers are product design values, not measurements of any effect.

## Achievements

| Method | Path                       | Description                                                                                                                     |
|--------|----------------------------|---------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/achievements/all`        | The catalogue. `include_hidden=true` adds hidden achievements. Each entry has its XP and coin reward, its `requirement` and `evaluated`. |
| GET    | `/achievements/user`       | The catalogue as the caller sees it, each entry flagged `earned`; a hidden achievement is listed once earned.                   |
| GET    | `/achievements/categories` | Achievement categories.                                                                                                         |
| GET    | `/achievements/rarities`   | Rarity tiers: `common`, `uncommon`, `rare`, `epic`, `legendary`.                                                                |

## Skill Trees

Nodes are progression markers on six practice themes. Unlocking a node records it on the account; it grants no session content, makes no claim about an effect and spends no XP.

| Method | Path                  | Request Model       | Description                                                                                                                                                                                        |
|--------|-----------------------|---------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/skill-trees`        | ---                 | The trees: `focus`, `calm`, `sleep`, `energy`, `creativity`, `resilience`.                                                                                                                         |
| GET    | `/skill-trees/{tree}` | ---                 | The tree's nodes (`level_required`, `xp_required`, `prerequisites`), each flagged `unlocked` and `available` (prerequisites held) for the caller. 404 for an unknown tree.                         |
| POST   | `/skill-trees/unlock` | `UnlockNodeRequest` | `{"node_id": ...}` (1–64 characters). 200 with the updated progress; 409 whose `detail` is `already_unlocked`, `level_too_low`, `prerequisites_missing` or `insufficient_xp`; 404 for an unknown node. |

## Challenges

| Method | Path                               | Request Model              | Description                                                                                                                                                                                                   |
|--------|------------------------------------|----------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/challenges/create`               | `CreateChallengeRequest`   | Operators only (403 otherwise). `name` (1–80), `description` (≤ 500), `type` (`daily`, `weekly`, `monthly`, `community`, `corporate`, `seasonal`), `goal` with `metric` (`sessions` or `minutes`) and `target` (1–10000), `duration_days` (1–92). Opens at creation. 201. |
| GET    | `/challenges/templates`            | ---                        | Ready-made bodies for `/challenges/create`.                                                                                                                                                                   |
| GET    | `/challenges/active`               | ---                        | Challenges open now, soonest ending first.                                                                                                                                                                    |
| GET    | `/challenges/{challenge_id}`       | ---                        | One challenge. 404 when absent.                                                                                                                                                                               |
| POST   | `/challenges/{challenge_id}/join`  | ---                        | Join an open challenge; joining twice changes nothing. 409 when the challenge is not open; 404 when absent.                                                                                                   |
| POST   | `/challenges/{challenge_id}/progress` | `ChallengeProgressRequest` | `{"amount": ...}` (finite, greater than 0, at most 1000) added to the caller's progress. 409 when not joined or not open; 404 when absent.                                                                  |

A challenge view carries `challenge_id`, `name`, `description`, `type`, `goal`, `starts_at`, `ends_at`, `open`, `participant_count`, `joined`, `your_progress`, `completed`, `progress_source` (`self_reported`) and `rewards_credited` (`false`). It never lists other participants.

## Leaderboard

| Method | Path                         | Request Model                     | Description                                                                                                                                            |
|--------|------------------------------|-----------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/leaderboard/global`        | Query `limit` (1–100, default 50), `offset` (0–100000) | `leaderboard` rows (`rank`, `display_name`, `xp`, `level`, `is_you`), `total` and `you` (the caller's row wherever it ranks, or `null`). Equal XP shares a rank. |
| GET    | `/leaderboard/participation` | ---                               | `participating`, `display_name`, `joined_at`.                                                                                                          |
| PUT    | `/leaderboard/participation` | `LeaderboardParticipationRequest` | Join under `display_name`, or rename (the join time is kept). 422 when the name breaks the policy below.                                               |
| DELETE | `/leaderboard/participation` | ---                               | Leave the leaderboard.                                                                                                                                 |
| GET    | `/leaderboard/friends`       | ---                               | The caller and its friends, opted-in accounts only, ranked as above.                                                                                   |

**Display names** are NFKC-normalised with whitespace collapsed, 2–32 characters, without control, format (bidirectional or zero-width), private-use, surrogate or unassigned characters, and without `@` (`src/fluctara/rewards/leaderboard.py`).

## Friends

| Method | Path                   | Request Model   | Description                                                                                                                                          |
|--------|------------------------|-----------------|------------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/friends`             | ---             | `friends` (both asked), `requested` (the caller asked) and `incoming` (asked the caller) account ids.                                                 |
| POST   | `/friends`             | `FriendRequest` | `{"friend_id": ...}`. `status` is `friends` when the other account had asked, otherwise `requested`. 422 for the caller's own id; 409 beyond 200 requests. |
| DELETE | `/friends/{friend_id}` | ---             | End the friendship, withdraw a request or decline one; both directions are removed.                                                                  |

A request counts only while the requester's own record exists, so erasing an account's data withdraws its requests everywhere.

## Source Files

| Component                         | Path                                     |
|-----------------------------------|------------------------------------------|
| REST routes                       | `src/fluctara/api/v1/rewards.py`         |
| Level curve                       | `src/fluctara/rewards/levels.py`         |
| Achievement catalogue             | `src/fluctara/rewards/achievements.py`   |
| Session time and awards           | `src/fluctara/rewards/listening.py`      |
| Skill trees and the unlock rule   | `src/fluctara/rewards/skill_trees.py`    |
| Challenge templates and views     | `src/fluctara/rewards/challenges.py`     |
| Display-name policy and ranking   | `src/fluctara/rewards/leaderboard.py`    |
| Persistence (`GenericStore`, engine `gamification`) | `src/fluctara/rewards/store.py` |

## Compatibility API status

Only operators can read `GET /api/v3/gamification/status`. The counts cover
the serving process. `active_users` counts accounts with a progress record,
`active_challenges` counts active challenges and `leaderboard_size` counts
accounts listed on the leaderboard.

Each account keeps its latest 16 outgoing friend requests and 16
challenge enrolments. A new request can end a friendship if it
displaces the earlier request that made the relationship mutual.
Updating progress refreshes that enrolment. An oversized friend ID
returns 422 when its JSON string exceeds 64 KiB in UTF-8.

The route returns HTTP 401 without authentication and HTTP 403 for other
signed-in accounts. They can still read their own progress, the catalogues
and the shared leaderboard.
