# Community & Social

**Module:** `src/fluctara/api/v1/community.py` **Prefix:** `/api/v1/community`

Social features: user profiles with badges, protocol marketplace, group entrainment sessions, and community challenges. All endpoints are backed by the `ORMCommunityStore`.

## Profiles

Profiles and follows act on the signed-in caller; no request names the caller's own id. Badges are awarded and removed by an operator only (an account listed in `FLUCTARA_OPERATOR_USERS`); any other account gets 403.

| Method | Path                 | Request Model          | Description                                                                                                                                                                               |
|--------|----------------------|------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/profiles`          | `CreateProfileRequest` | Create or replace the caller's profile: `display_name`, optional `bio`, `avatar_url` and `specialties`. A new or replaced profile has no badges.                                         |
| GET    | `/profiles`          | ---                    | The caller's profile. 404 if there is none.                                                                                                                                               |
| PATCH  | `/profiles`          | `UpdateProfileRequest` | Update the caller's `bio`, `avatar_url` or `specialties`; null fields are left as they are, and other fields (badges included) are ignored. 404 if there is no profile.                 |
| POST   | `/profiles/follow`   | `FollowRequest`        | The caller follows `target_id`.                                                                                                                                                           |
| POST   | `/profiles/unfollow` | `FollowRequest`        | The caller stops following `target_id`.                                                                                                                                                   |
| POST   | `/profiles/badge`    | `AwardBadgeRequest`    | Operator only. Award `badge` to the profile of `user_id`; awarding a badge the profile holds changes nothing. Returns the profile; 404 if `user_id` has none, 422 on an invalid badge.   |
| DELETE | `/profiles/badge`    | query `user_id`, `badge` | Operator only. Remove every copy of `badge` from the profile of `user_id`; removing one it does not hold changes nothing. The badge is matched as stored, the empty string included. Returns the profile; 404 if there is none. |
| GET    | `/experts`           | ---                    | Profiles that list at least one specialty (specialties are self-declared).                                                                                                                |

Badges stored before 2026-11-24, when any account could award itself any text, stay on their profiles until an operator removes them.

### Request Models

**CreateProfileRequest:**

``` json
{
  "display_name": "Alice",
  "bio": "Meditation practitioner for 10 years",
  "avatar_url": "https://example.com/avatar.jpg",
  "specialties": ["meditation", "breathwork", "sleep"]
}
```

**FollowRequest:**

``` json
{
  "target_id": "user_99"
}
```

**AwardBadgeRequest** (`badge`: 1–64 letters, digits, `_` or `-`, starting with a letter or a digit; no other fields):

``` json
{
  "user_id": "user_42",
  "badge": "seven_day_streak"
}
```

## Marketplace

| Method | Path                                  | Request Model          | Description                                                                                                                                                                                               |
|--------|---------------------------------------|------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/marketplace/share`                  | `ShareProtocolRequest` | Share a protocol as the caller (the creator is the signed-in account). Provide `creator_name`, `name`, `description`, `goal`, `parameters` dict, `visibility` and `tags` list. `visibility`: `"public"` (default) and `"community"` — every signed-in account; `"private"` — the creator only; `"friends"` — the creator and the accounts that are the creator's friends in `/api/v1/gamification/friends` (both asked), checked at every request, so ending the friendship ends access. Anyone else gets 404 on read, download, like and rate, and the share is not browsed. |
| POST   | `/marketplace/browse`                 | `BrowseRequest`        | Browse available protocols with filtering and sorting. Filter by `goal` and/or `tags`; sort by `"downloads"`, `"likes"`, `"rating"`, `"newest"`; paginate with `limit` (1--100, default 20) and `offset`. |
| GET    | `/marketplace/{protocol_id}`          | ---                    | Retrieve a shared protocol by ID, including download/like counts and average rating. 404 if not found.                                                                                                    |
| POST   | `/marketplace/{protocol_id}/download` | Query params           | Download a protocol to the user's library. Pass `user_id` as a query parameter. Increments the download counter. 404 if the protocol does not exist.                                                      |
| POST   | `/marketplace/{protocol_id}/like`     | ---                    | Like a protocol. Increments the like counter. 404 if not found.                                                                                                                                           |
| POST   | `/marketplace/{protocol_id}/rate`     | `RateRequest`          | Rate a protocol (1.0--5.0). Updates the running average rating. 404 if not found.                                                                                                                         |
| GET    | `/marketplace/user/{user_id}/library` | ---                    | List all protocols a user has downloaded to their library.                                                                                                                                                |

### Request Models

**ShareProtocolRequest:**

``` json
{
  "creator_id": "user_42",
  "creator_name": "Alice",
  "name": "Deep Focus Alpha",
  "description": "30-minute alpha entrainment for deep work",
  "goal": "focus",
  "parameters": {"carrier_hz": 400, "beat_hz": 10, "duration_s": 1800},
  "visibility": "public",
  "tags": ["focus", "alpha", "work"]
}
```

**BrowseRequest:**

``` json
{
  "goal": "meditation",
  "tags": ["theta"],
  "sort_by": "rating",
  "limit": 10,
  "offset": 0
}
```

**RateRequest:**

``` json
{
  "rating": 4.5
}
```

## Group Sessions

| Method | Path                              | Request Model          | Description                                                                                                                                                                                                                    |
|--------|-----------------------------------|------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/sessions`                       | `CreateSessionRequest` | Create a group entrainment session. Provide `host_id`, `host_name`, `title`, `description`, `mode` (`"guided"`, `"freeform"`, `"collaborative"`), `protocol` dict, `max_participants` (2--100), and optional `scheduled_time`. |
| POST   | `/sessions/{session_id}/join`     | `JoinLeaveRequest`     | Join a group session. Provide `user_id`. 404 if the session does not exist or is not joinable (full or ended).                                                                                                                 |
| POST   | `/sessions/{session_id}/leave`    | `JoinLeaveRequest`     | Leave a group session. 404 if not found.                                                                                                                                                                                       |
| POST   | `/sessions/{session_id}/start`    | Query params           | Start a group session. Only the `host_id` (query parameter) can start the session. 403 if not the host or session not found.                                                                                                   |
| POST   | `/sessions/{session_id}/end`      | Query params           | End a group session. Only the `host_id` can end it. 403 if not the host or session not found.                                                                                                                                  |
| POST   | `/sessions/{session_id}/messages` | `SendMessageRequest`   | Send a chat message in a group session. Provide `user_id`, `user_name`, and `content`. 404 if session not found.                                                                                                               |
| GET    | `/sessions/{session_id}/messages` | Query params           | Retrieve chat messages for a session. `limit` controls how many to return (default 50).                                                                                                                                        |
| GET    | `/sessions/active`                | ---                    | List all currently active group sessions.                                                                                                                                                                                      |
| GET    | `/sessions/scheduled`             | ---                    | List all scheduled (not yet started) group sessions.                                                                                                                                                                           |

### Request Models

**CreateSessionRequest:**

``` json
{
  "host_id": "user_42",
  "host_name": "Alice",
  "title": "Evening Meditation Circle",
  "description": "Guided theta meditation for relaxation",
  "mode": "guided",
  "protocol": {"type": "theta_meditation", "duration_s": 1200},
  "max_participants": 20,
  "scheduled_time": "2026-03-25T20:00:00Z"
}
```

**JoinLeaveRequest:**

``` json
{
  "user_id": "user_99"
}
```

**SendMessageRequest:**

``` json
{
  "user_id": "user_99",
  "user_name": "Bob",
  "content": "Ready to begin!"
}
```

### Multi-person rooms (`/api/v2/multiperson`) — retired 2026-11-22

The routes are gone; the group rooms of `/api/v1/sessions/group` and `/ws/group` (see [WebSockets](websockets.md)) do what they did, under the collective-session rules: join by code (`POST …/rooms/join`), leave, host-only start / pause / resume / end, and a participant's EVS score shared only as they choose instead of the open per-member readings and their plain average ("coherence"). The operator status and the sync modes have no successor. Readings that such rooms stored are still cleared when `PUR-BIOMETRIC` is withdrawn (`src/fluctara/privacy/retired_multiperson.py`).

## Challenges

| Method | Path                                  | Request Model            | Description                                                                                                                                                                                        |
|--------|---------------------------------------|--------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/challenges`                         | `CreateChallengeRequest` | Create a community challenge. Provide `creator_id`, `title`, `description`, `challenge_type` (`"streak"`, `"total"`, `"improvement"`), `goal_value`, `start_date`, `end_date`, and `rewards` list. |
| POST   | `/challenges/{challenge_id}/join`     | `JoinChallengeRequest`   | Join a challenge. Provide `user_id`. 404 if the challenge does not exist.                                                                                                                          |
| POST   | `/challenges/{challenge_id}/progress` | `UpdateProgressRequest`  | Update progress toward a challenge goal. Provide `user_id` and `value` (the increment). 404 if the challenge or participant is not found.                                                          |
| GET    | `/challenges/active`                  | ---                      | List all currently active challenges.                                                                                                                                                              |
| GET    | `/challenges/user/{user_id}`          | ---                      | List all challenges a user has joined, with progress.                                                                                                                                              |

### Request Models

**CreateChallengeRequest:**

``` json
{
  "creator_id": "user_42",
  "title": "7-Day Meditation Streak",
  "description": "Meditate every day for a week",
  "challenge_type": "streak",
  "goal_value": 7.0,
  "start_date": "2026-03-25",
  "end_date": "2026-04-01",
  "rewards": ["streak_master_badge", "50_bonus_xp"]
}
```

**UpdateProgressRequest:**

``` json
{
  "user_id": "user_42",
  "value": 1.0
}
```

## Source Files

| Component                   | Location                              |
|-----------------------------|---------------------------------------|
| Community REST routes       | `src/fluctara/api/v1/community.py`    |
| Community suite (in-memory) | `src/fluctara/community/suite.py`     |
| Community ORM engine        | `src/fluctara/community/orm_store.py` |
