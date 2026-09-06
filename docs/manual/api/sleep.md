# Sleep, Circadian & Dream Protocols

**Module:** `src/fluctara/api/v1/sleep.py` **Prefix:** `/api/v1/sleep`

Advanced sleep entrainment covering sleep-stage-targeted sessions, circadian rhythm profiling with time-of-day recommendations, and lucid dream induction protocols. All endpoints are backed by the `ORMSleepStore`.

## REST Endpoints

| Method | Path                             | Request Model        | Description                                                                                                                                                                                                                               |
|--------|----------------------------------|----------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/sessions/start`                | Query params         | Start a sleep entrainment session targeting a specific sleep stage. `target_stage` selects the target (default `"n3"` for deep sleep). Valid stages: `"n1"`, `"n2"`, `"n3"`, `"rem"`. Returns session metadata with generated session ID. |
| POST   | `/sessions/{session_id}/stage`   | `StageUpdateRequest` | Update the detected sleep stage for an active session. Provide `stage` (e.g. `"n2"`) and `duration_min` spent in the previous stage. The engine adjusts entrainment frequencies accordingly. 404 if the session is not found.             |
| POST   | `/sessions/{session_id}/stop`    | ---                  | Stop a sleep session and compute the final sleep report including stage durations, transitions, and sleep efficiency. 404 if not found.                                                                                                   |
| GET    | `/sessions/{session_id}`         | ---                  | Retrieve a sleep session by ID, including current or final stage data. 404 if not found.                                                                                                                                                  |
| GET    | `/sessions`                      | Query params         | List recent sleep sessions. `limit` controls pagination (default 20). Returns sessions newest-first.                                                                                                                                      |
| POST   | `/circadian/profile`             | `CircadianRequest`   | Create or update a circadian profile. Provide `user_id`, `chronotype` (`"morning"`, `"intermediate"`, `"evening"`), `wake_time` (HH:MM), and `sleep_time` (HH:MM). Used to optimise session timing and protocol selection.                |
| GET    | `/circadian/{user_id}`           | ---                  | Retrieve the circadian profile for a user. 404 if no profile exists.                                                                                                                                                                      |
| GET    | `/circadian/{user_id}/recommend` | Query params         | Get a circadian-aware recommendation for the given `hour` (0--23, default 12). Returns the optimal protocol type, expected effectiveness, and reasoning based on the user's chronotype.                                                   |
| POST   | `/dreams/start`                  | Query params         | Start a dream/lucid-dream session. `protocol` selects the induction method (default `"lucid_induction"`). Returns session metadata.                                                                                                       |
| POST   | `/dreams/{session_id}/cue`       | ---                  | Send a lucidity cue to an active dream session. The cue triggers a specific audio pattern designed to promote lucid awareness during REM sleep. 404 if the session is not found.                                                          |
| POST   | `/dreams/{session_id}/stop`      | `DreamReportRequest` | Stop a dream session and attach an optional `dream_report` (free-text narrative). Returns the final session summary. 404 if not found.                                                                                                    |
| GET    | `/dreams`                        | Query params         | List recent dream sessions. `limit` controls pagination (default 20).                                                                                                                                                                     |
| GET    | `/stages`                        | ---                  | Return the frequency mapping for all sleep stages. Each stage lists its `low_hz` and `high_hz` bounds used for entrainment targeting.                                                                                                     |

## Request Models

**StageUpdateRequest:**

``` json
{
  "stage": "n3",
  "duration_min": 12.5
}
```

**CircadianRequest:**

``` json
{
  "user_id": "user_42",
  "chronotype": "evening",
  "wake_time": "08:30",
  "sleep_time": "00:30"
}
```

**DreamReportRequest:**

``` json
{
  "dream_report": "Flying over a vast ocean. Became lucid when I noticed the water was silver."
}
```

## Sleep Stages Reference

The sleep suite uses the following frequency ranges for stage-targeted entrainment:

| Stage | Low Hz | High Hz | Description                       |
|-------|--------|---------|-----------------------------------|
| `n1`  | 4.0    | 8.0     | Light sleep onset (theta band)    |
| `n2`  | 11.0   | 16.0    | Sleep spindle range (sigma band)  |
| `n3`  | 0.5    | 4.0     | Deep/slow-wave sleep (delta band) |
| `rem` | 15.0   | 30.0    | REM sleep (beta band activity)    |

Exact values are sourced from `fluctara.sleep.suite.STAGE_FREQUENCIES` and can be retrieved at runtime via `GET /api/v1/sleep/stages`.

## Source Files

| Component               | Location                          |
|-------------------------|-----------------------------------|
| Sleep REST routes       | `src/fluctara/api/v1/sleep.py`    |
| Sleep suite (in-memory) | `src/fluctara/sleep/suite.py`     |
| Sleep ORM store         | `src/fluctara/sleep/orm_store.py` |
