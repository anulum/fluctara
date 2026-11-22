# Community & Social

**Module:** `src/fluctara/api/v1/community.py` **Prefix:** `/api/v1/community`

Social features: user profiles with badges, protocol marketplace, group entrainment sessions, and community challenges. All endpoints are backed by the `ORMCommunityStore`.

## Profiles

| Method | Path                        | Request Model          | Description                                                                                                                    |
|--------|-----------------------------|------------------------|--------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/profiles`                 | `CreateProfileRequest` | Create a community profile. Provide `user_id`, `display_name`, optional `bio`, `avatar_url`, and `specialties` list.           |
| GET    | `/profiles/{user_id}`       | ---                    | Retrieve a community profile by user ID. 404 if not found.                                                                     |
| PATCH  | `/profiles/{user_id}`       | `UpdateProfileRequest` | Update profile fields. Only non-null fields in the request are applied (`bio`, `avatar_url`, `specialties`). 404 if not found. |
| POST   | `/profiles/follow`          | `FollowRequest`        | Follow a user. Provide `follower_id` and `target_id`.                                                                          |
| POST   | `/profiles/unfollow`        | `FollowRequest`        | Unfollow a user. Same request shape as follow.                                                                                 |
| POST   | `/profiles/{user_id}/badge` | `AwardBadgeRequest`    | Award a badge to a user. Provide the `badge` identifier string. 404 if the profile does not exist.                             |
| GET    | `/experts`                  | ---                    | List community experts (users with expert-level specialties).                                                                  |

### Request Models

**CreateProfileRequest:**

``` json
{
  "user_id": "user_42",
  "display_name": "Alice",
  "bio": "Meditation practitioner for 10 years",
  "avatar_url": "https://example.com/avatar.jpg",
  "specialties": ["meditation", "breathwork", "sleep"]
}
```

**FollowRequest:**

``` json
{
  "follower_id": "user_42",
  "target_id": "user_99"
}
```

**AwardBadgeRequest:**

``` json
{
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

### Multi-person rooms (`/api/v2/multiperson`)

**Module:** `src/fluctara/api/v1/multipersoncompat.py`

Rooms with a join code, a leader who starts, pauses and ends the session and sets the sync mode, and participants who submit their own readings to `POST /rooms/{room_id}/biometrics` (heart rate, HRV, breathing rate, coherence, EEG alpha and theta, skin conductance). Every member of the room reads every participant's readings and the group coherence computed from them; a non-member is refused like a missing room. Rooms are stored in the application database.

**Biometric choice.** Because the readings are biometric and shown to the other members, `POST /rooms/{room_id}/biometrics` needs the explicit `PUR-BIOMETRIC` choice and otherwise answers 403 `privacy_choice_required` (reason `missing_grant`). Withdrawing `PUR-BIOMETRIC` clears the account's readings in every room it takes part in, including rooms led by someone else; membership, names and the other participants' readings stay. Until 2026-11-19 readings were stored without checking the choice and stayed after a withdrawal.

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
