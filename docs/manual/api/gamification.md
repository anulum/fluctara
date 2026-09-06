# Gamification System

**Module:** `src/fluctara/api/v1/gamification.py` **Prefix:** `/api/v1/gamification`

XP, coins, streaks, levelling, achievements, skill trees, challenges, leaderboards, and rewards. All endpoints require authentication (`Authorization: Bearer <token>`). All endpoints are backed by the `ORMGamificationStore`.

## XP, Coins & Streak

| Method | Path             | Request Model         | Description                                                                                                                                               |
|--------|------------------|-----------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/xp/add`        | `AddXPRequest`        | Award XP to a user. Provide `user_id` and `amount` (\>= 1, default 50). Triggers level-up checks automatically.                                           |
| POST   | `/coins/add`     | `AddCoinsRequest`     | Award coins to a user. Provide `user_id` and `amount` (\>= 1, default 10).                                                                                |
| POST   | `/streak/update` | `StreakUpdateRequest` | Record a daily activity for streak tracking. Provide `user_id`. Extends the current streak if called on consecutive days; resets it if a day was skipped. |

### Request Models

**AddXPRequest:**

``` json
{
  "user_id": "user_42",
  "amount": 100
}
```

**AddCoinsRequest:**

``` json
{
  "user_id": "user_42",
  "amount": 25
}
```

## Progress & Levels

| Method | Path                  | Request Model | Description                                                                                                                                                                             |
|--------|-----------------------|---------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/progress/{user_id}` | ---           | Retrieve a user's gamification progress: total XP, current level, XP to next level, coins balance, current streak length, streak record, unlocked skill nodes, and earned achievements. |
| GET    | `/levels`             | ---           | Return the full level table. Each entry includes `level`, `xp_required` (cumulative), and `xp_to_next` (XP needed for the following level).                                             |

## Achievements

| Method | Path                           | Request Model              | Description                                                                                                                                                                            |
|--------|--------------------------------|----------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/achievements/check`          | `CheckAchievementsRequest` | Evaluate whether a user has earned new achievements based on provided `stats` dict (e.g. `{"total_sessions": 50, "streak_days": 14}`). Returns a list of newly earned achievement IDs. |
| GET    | `/achievements/user/{user_id}` | ---                        | List all achievements a user has earned, with unlock timestamps and descriptions.                                                                                                      |
| GET    | `/achievements/all`            | Query params               | List all available achievements. Pass `include_hidden=true` to include secret achievements. Returns ID, name, description, category, rarity, and unlock criteria.                      |
| GET    | `/achievements/categories`     | ---                        | List achievement categories (e.g. `"practice"`, `"social"`, `"exploration"`, `"mastery"`).                                                                                             |
| GET    | `/achievements/rarities`       | ---                        | List achievement rarity tiers (e.g. `"common"`, `"uncommon"`, `"rare"`, `"epic"`, `"legendary"`).                                                                                      |

### Request Models

**CheckAchievementsRequest:**

``` json
{
  "user_id": "user_42",
  "stats": {
    "total_sessions": 50,
    "streak_days": 14,
    "protocols_tried": 8,
    "community_shares": 3
  }
}
```

## Skill Trees

| Method | Path                  | Request Model       | Description                                                                                                                                                                                 |
|--------|-----------------------|---------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/skill-trees`        | ---                 | List available skill trees. Each tree has an `id` and `name` (e.g. `"meditation"`, `"biofeedback"`, `"sleep"`, `"social"`).                                                                 |
| GET    | `/skill-trees/{tree}` | Query params        | Retrieve all nodes in a skill tree with their unlock status for `user_id` (default `"default"`). Each node includes prerequisites, cost, and unlocked flag. 404 if the tree does not exist. |
| POST   | `/skill-trees/unlock` | `UnlockNodeRequest` | Unlock a skill tree node. Provide `user_id` and `node_id`. Validates that prerequisites are met and the user has sufficient XP. 404 if the node does not exist.                             |

### Request Models

**UnlockNodeRequest:**

``` json
{
  "user_id": "user_42",
  "node_id": "meditation_advanced_focus"
}
```

## Challenges

| Method | Path                                  | Request Model              | Description                                                                                                                                                                                                                               |
|--------|---------------------------------------|----------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/challenges/create`                  | `CreateChallengeRequest`   | Create a gamification challenge. Provide `name`, `description`, `type` (`"weekly"`, `"monthly"`, `"special"`), `goal` dict, `xp_reward` (default 100), `coin_reward` (default 20), optional `badge_reward`, `start_time`, and `end_time`. |
| POST   | `/challenges/{challenge_id}/join`     | `JoinChallengeRequest`     | Join a challenge. Provide `user_id`. 404 if the challenge does not exist.                                                                                                                                                                 |
| POST   | `/challenges/{challenge_id}/progress` | `ChallengeProgressRequest` | Update progress toward a challenge goal. Provide `user_id` and `value`. 404 if the challenge is not found.                                                                                                                                |
| GET    | `/challenges/active`                  | ---                        | List all currently active challenges.                                                                                                                                                                                                     |
| GET    | `/challenges/templates`               | ---                        | List challenge templates (reusable challenge definitions).                                                                                                                                                                                |
| GET    | `/challenges/{challenge_id}`          | ---                        | Retrieve a challenge by ID with participant list and progress. 404 if not found.                                                                                                                                                          |

### Request Models

**CreateChallengeRequest:**

``` json
{
  "name": "Weekly Meditation Master",
  "description": "Complete 5 meditation sessions this week",
  "type": "weekly",
  "goal": {"metric": "sessions", "target": 5, "protocol_type": "meditation"},
  "xp_reward": 200,
  "coin_reward": 50,
  "badge_reward": "weekly_master",
  "start_time": "2026-03-24T00:00:00Z",
  "end_time": "2026-03-30T23:59:59Z"
}
```

**ChallengeProgressRequest:**

``` json
{
  "user_id": "user_42",
  "value": 1.0
}
```

## Leaderboard

| Method | Path                             | Request Model              | Description                                                                                                                                    |
|--------|----------------------------------|----------------------------|------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/leaderboard/update`            | `LeaderboardUpdateRequest` | Update a user's leaderboard score. Provide `user_id`, `score_type` (e.g. `"total_xp"`, `"weekly_sessions"`, `"streak_days"`), and `value`.     |
| GET    | `/leaderboard/global`            | Query params               | Retrieve the global leaderboard. Paginate with `limit` (default 50) and `offset` (default 0). Returns ranked entries with user IDs and scores. |
| POST   | `/leaderboard/friends/{user_id}` | `AddFriendRequest`         | Add a friend to the user's friends leaderboard. Provide `friend_id`.                                                                           |
| GET    | `/leaderboard/friends/{user_id}` | ---                        | Retrieve the friends-only leaderboard for a user. Returns ranked entries for the user and their friends.                                       |

### Request Models

**LeaderboardUpdateRequest:**

``` json
{
  "user_id": "user_42",
  "score_type": "total_xp",
  "value": 2450.0
}
```

**AddFriendRequest:**

``` json
{
  "friend_id": "user_99"
}
```

## Rewards

| Method | Path                            | Request Model     | Description                                                                                                                                                         |
|--------|---------------------------------|-------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/rewards/unlockables`          | Query params      | List available unlockable rewards for `user_id` (default `"default"`). Filters based on the user's unlocked skill nodes. Returns items with costs and descriptions. |
| POST   | `/rewards/purchase/{unlock_id}` | `PurchaseRequest` | Purchase an unlockable reward using coins. Provide `user_id` and `user_coins` (current balance for validation). 404 if the reward does not exist.                   |
| GET    | `/rewards/partners`             | ---               | List partner rewards (third-party offers, discounts, etc.).                                                                                                         |
| POST   | `/rewards/redeem/{reward_id}`   | `RedeemRequest`   | Redeem a partner reward. Provide `user_id`. Returns redemption confirmation with any codes or links.                                                                |

### Request Models

**PurchaseRequest:**

``` json
{
  "user_id": "user_42",
  "user_coins": 500
}
```

## Summary

| Method | Path                 | Request Model | Description                                                                                                                                                                                  |
|--------|----------------------|---------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/summary/{user_id}` | ---           | Comprehensive gamification summary for a user. Aggregates XP, level, coins, streak, achievement count, unlocked skill nodes, active challenges, and leaderboard rank into a single response. |

## Source Files

| Component                      | Location                                 |
|--------------------------------|------------------------------------------|
| Gamification REST routes       | `src/fluctara/api/v1/gamification.py`    |
| Gamification suite (in-memory) | `src/fluctara/gamification/suite.py`     |
| Gamification ORM engine        | `src/fluctara/gamification/orm_store.py` |
