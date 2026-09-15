# Rewards

**Module:** `src/fluctara/api/v1/rewards.py` **Prefix:** `/api/v1/gamification`

Levels, XP, coins, streaks, achievements, skill trees, challenges, the opt-in leaderboard and friendships. The prefix keeps the path the app already calls. All endpoints require authentication (`Authorization: Bearer <token>`) and act on the account in the token. State is persisted by `RewardsStore` (`src/fluctara/rewards/store.py`).

## Integrity rules

- **No request awards anything.** XP, coins, streak days and earned achievements are written only by the server. No route adds XP or coins, extends a streak, evaluates achievements from client statistics, or accepts a coin balance. Awarding them for completed sessions is not switched on yet, so a new account stays at level 1 until it is.
- **No partner rewards or purchases.** There are no partner offers, vouchers or coin purchases. Partner rewards will exist only through a partner programme with signed agreements.
- **The leaderboard is opt-in and anonymous.** An account appears only after it chooses a display name. Rows carry the display name, the XP the server holds, the level derived from it and whether the row is the caller's; never an account identifier.
- **Friendship needs both accounts.** A request is pending until the other account asks too.
- **Operators create challenges.** Participants record their own progress, which is labelled `self_reported` and credits no reward.

The routes `POST /xp/add`, `/coins/add`, `/streak/update`, `/achievements/check`, `/leaderboard/update`, `GET /rewards/unlockables`, `POST /rewards/purchase/{id}`, `GET /rewards/partners` and `POST /rewards/redeem/{id}` were removed: they let an account award itself or trusted a named balance, and no real unlockable or partner reward stood behind the reward routes.

## Progress & Levels

| Method | Path        | Description                                                                                                                                                                                  |
|--------|-------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/progress` | The caller's `xp`, `level`, `coins`, `streak_days`, `streak_best`, earned `achievements` and `skill_nodes_unlocked`. Reading creates no record. The level is always derived from XP.       |
| GET    | `/levels`   | The level curve: for each of the 20 levels `level`, `xp_required` (cumulative) and `xp_to_next` (XP between this level and the next; `0` at level 20).                                     |
| GET    | `/summary`  | `user_id`, the `progress` object above and `achievements_count`.                                                                                                                             |

Levels are reached at 0, 100, 250, 500, 1000, 1750, 2750, 4000, 5500, 7500, 10000, 13500, 18000, 23500, 30000, 38000, 47000, 57000, 68000 and 80000 XP (`src/fluctara/rewards/levels.py`).

## Achievements

| Method | Path                       | Description                                                                                                                     |
|--------|----------------------------|---------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/achievements/all`        | The catalogue. `include_hidden=true` adds hidden achievements. Each entry has its XP and coin reward and its `requirement`.     |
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
| Skill trees and the unlock rule   | `src/fluctara/rewards/skill_trees.py`    |
| Challenge templates and views     | `src/fluctara/rewards/challenges.py`     |
| Display-name policy and ranking   | `src/fluctara/rewards/leaderboard.py`    |
| Persistence (`GenericStore`, engine `gamification`) | `src/fluctara/rewards/store.py` |
