# Analytics, Reporting & Data Collection

Three ORM-backed API groups covering session analytics, compliance reporting, and GDPR-compliant data collection.

## `/api/v1/analytics` — Session Analytics

**Module:** `src/fluctara/api/v1/analytics.py` **Prefix:** `/api/v1/analytics`

Track session outcomes, compute user metrics and trends, manage goals, and surface AI-generated insights. All endpoints are backed by the `ORMSessionAnalytics`.

### REST Endpoints

| Method | Path                                       | Request Model          | Description                                                                                                                                                                                                                                  |
|--------|--------------------------------------------|------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/sessions/record`                         | `RecordSessionRequest` | Record a completed session. Accepts `user_id`, `protocol_type`, `duration_seconds`, `completed` flag, optional `pre_rating` and `post_rating` (1--10), `biometrics` dict, and `tags` list. A unique `session_id` is generated automatically. A non-empty `biometrics` needs the explicit `PUR-BIOMETRIC` choice (403 `privacy_choice_required` without it, since 2026-11-19, also on the `/api/v3/analytics` path); withdrawing the choice empties the readings of the caller's recorded sessions and keeps the sessions. |
| GET    | `/metrics/{user_id}`                       | Query params           | Compute aggregate metrics for a user. `time_range` selects the window (`"week"`, `"month"`, `"year"`, `"all"`; default `"month"`). Returns total sessions, average duration, completion rate, and rating delta.                              |
| GET    | `/history/{user_id}`                       | Query params           | List session records for a user. `limit` controls the number returned (1–200, default 50). Returns sessions newest-first.                                                                                                                           |
| GET    | `/trends/{user_id}`                        | Query params           | Compute trend data for a specific `metric` (default `"duration"`). Returns time-series data points suitable for charting.                                                                                                                    |
| POST   | `/goals`                                   | `CreateGoalRequest`    | Create a user goal. Specify `goal_type` (e.g. `"meditation"`), `target_value`, `unit` (e.g. `"sessions"`), and `target_days`.                                                                                                                |
| GET    | `/goals/{user_id}`                         | ---                    | List all goals for a user, including progress and status.                                                                                                                                                                                    |
| PATCH  | `/goals/{user_id}/{goal_id}`               | Query params           | Update goal progress. Pass `current` (float) as a query parameter to set the current value. 404 if the goal does not exist.                                                                                                                  |
| GET    | `/insights/{user_id}`                      | Query params           | Retrieve AI-generated insights for a user. `limit` controls the count (1–200, default 10). Insights include personalised observations and protocol recommendations.                                                                                 |
| POST   | `/insights/{user_id}/{insight_id}/dismiss` | ---                    | Dismiss an insight so it is no longer returned. 404 if not found.                                                                                                                                                                            |

### Request Models

**RecordSessionRequest:**

``` json
{
  "user_id": "user_42",
  "protocol_type": "instant_calm",
  "duration_seconds": 600,
  "completed": true,
  "pre_rating": 4,
  "post_rating": 8,
  "biometrics": {"avg_hr": 68, "hrv_rmssd": 42.5},
  "tags": ["evening", "stress_relief"]
}
```

**CreateGoalRequest:**

``` json
{
  "user_id": "user_42",
  "goal_type": "meditation",
  "target_value": 20.0,
  "unit": "sessions",
  "target_days": 30
}
```

## Session analytics in the compatibility API

The compatibility API keeps the last 10,000 sessions per account in
process memory. Restarting the process clears them. The `all_time` window
covers every retained session. Other windows cover the last 1, 7, 30, 90
or 365 days.

Send `started_at` and `ended_at` to `POST /api/v3/analytics/sessions/record`.
The service treats timestamps without offsets as UTC and converts explicit
offsets to UTC. An end before the start returns 422. Active duration is a
separate nonnegative whole number of seconds. Ratings are integers from
1 to 10. Readings must be finite JSON numbers and require biometric consent.

History orders sessions by start time before applying the limit. Streaks,
charts and trends use the UTC start date. Each chart and trend reports the
selected metric for that day. Duration is in minutes. Effectiveness is the
mean post-session score times ten. Engagement is the completion percentage.
Consistency uses the session count divided by the reporting period in days,
multiplied by 200 and capped at 100. For lifetime reports the period starts
on the earliest retained date.

Improvement compares only sessions with both ratings. Each average rating
still uses every available value. Biometric changes compare the earliest
and latest observations of each signal by session time. The compatibility
response uses zero when there are fewer than two readings, the baseline
is zero or the percentage falls outside the finite numeric range.

## `/api/v1/reporting` — Reporting & Compliance

**Module:** `src/fluctara/api/v1/reporting.py` **Prefix:** `/api/v1/reporting`

Generate, schedule, and submit compliance reports. Supports multi-tenant operation with per-tenant report isolation. All endpoints are backed by the `ORMReportStore`.

### REST Endpoints

| Method | Path                                  | Request Model       | Description                                                                                                                                                                     |
|--------|---------------------------------------|---------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/types`                              | ---                 | List available report types (e.g. `"clinical_outcomes"`, `"compliance_audit"`, `"usage_summary"`).                                                                              |
| POST   | `/reports`                            | `ReportRequest`     | Generate a report. Specify `report_type`, optional `title`, `tenant_id`, and `metadata` dict.                                                                                   |
| GET    | `/reports`                            | Query params        | List reports, optionally filtered by `tenant_id`. `limit` controls pagination (default 20).                                                                                     |
| GET    | `/reports/{report_id}`                | ---                 | Retrieve a single report by ID. 404 if not found.                                                                                                                               |
| POST   | `/schedules`                          | `ScheduleRequest`   | Create a recurring report schedule. Specify `report_type`, `frequency` (e.g. `"daily"`, `"weekly"`, `"monthly"`), and `tenant_id`.                                              |
| GET    | `/schedules`                          | Query params        | List report schedules, optionally filtered by `tenant_id`.                                                                                                                      |
| GET    | `/schedules/{schedule_id}`            | ---                 | Retrieve a single schedule by ID. 404 if not found.                                                                                                                             |
| PATCH  | `/schedules/{schedule_id}/toggle`     | ---                 | Toggle a schedule between active and paused. 404 if not found.                                                                                                                  |
| DELETE | `/schedules/{schedule_id}`            | ---                 | Delete a report schedule. 404 if not found.                                                                                                                                     |
| POST   | `/submissions`                        | `SubmissionRequest` | Create a regulatory submission record for a generated report. Specify `report_id`, `authority` (e.g. `"FDA"`, `"EMA"`), and optional `notes`. 404 if the report does not exist. |
| POST   | `/submissions/{submission_id}/submit` | ---                 | Mark a submission as officially submitted. 404 if not found.                                                                                                                    |
| PATCH  | `/submissions/{submission_id}/status` | Query params        | Update submission status (e.g. `"under_review"`, `"accepted"`, `"rejected"`). Pass `status` as a query parameter. 404 if not found.                                             |
| GET    | `/submissions`                        | Query params        | List submissions, optionally filtered by `report_id`.                                                                                                                           |
| GET    | `/submissions/{submission_id}`        | ---                 | Retrieve a single submission by ID. 404 if not found.                                                                                                                           |
| GET    | `/dashboard`                          | Query params        | Aggregate dashboard metrics for a `tenant_id`. Returns report counts, schedule status, and submission pipeline statistics.                                                      |

### Request Models

**ReportRequest:**

``` json
{
  "report_type": "clinical_outcomes",
  "title": "Q1 2026 Outcomes",
  "tenant_id": "clinic_north",
  "metadata": {"quarter": "Q1", "year": 2026}
}
```

**ScheduleRequest:**

``` json
{
  "report_type": "usage_summary",
  "frequency": "weekly",
  "tenant_id": "clinic_north"
}
```

**SubmissionRequest:**

``` json
{
  "report_id": "rpt_abc123",
  "authority": "FDA",
  "notes": "Initial 510(k) submission"
}
```

## `/api/v1/data` — Data Collection (GDPR-compliant)

**Module:** `src/fluctara/api/v1/datacollection.py` **Prefix:** `/api/v1/data`

GDPR-compliant data collection covering consent management, outcome tracking, self-report surveys, data export, and right-to-erasure. All endpoints are backed by the `ORMDataCollectionStore`.

### REST Endpoints

| Method | Path                                 | Request Model    | Description                                                                                                                                           |
|--------|--------------------------------------|------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/consent/grant`                     | `ConsentRequest` | Grant data-processing consent for a specific `purpose` (e.g. `"analytics"`, `"research"`). Records the `ip_address` for audit.                        |
| POST   | `/consent/revoke`                    | `ConsentRequest` | Revoke a previously granted consent. 404 if no active consent exists for the user and purpose.                                                        |
| GET    | `/consent/{user_id}`                 | ---              | List all consent records for a user (active and revoked).                                                                                             |
| GET    | `/consent/{user_id}/check/{purpose}` | ---              | Check whether a user has active consent for a specific purpose. Returns `{"has_consent": bool}`.                                                      |
| POST   | `/outcomes`                          | `OutcomeRequest` | Record a session outcome with optional pre/post scores and biometric data. Links to `user_id`, `session_id`, and `protocol_id`. A non-empty `biometrics` needs the explicit `PUR-BIOMETRIC` choice (403 `privacy_choice_required` without it, since 2026-11-19); withdrawing the choice empties the readings of the caller's outcomes and keeps the outcomes. |
| GET    | `/outcomes/{user_id}`                | Query params     | List outcome records for a user. `limit` controls pagination (1–200, default 50).                                                                            |
| POST   | `/reports`                           | `ReportRequest`  | Submit a self-report survey. Fields include `mood`, `stress`, `energy`, `sleep_quality`, and `pain_level` (all 1--10 scales), plus free-text `notes`. |
| GET    | `/reports/{user_id}`                 | Query params     | List self-report submissions for a user. `limit` controls pagination (1–200, default 50).                                                                    |
| GET    | `/export/{user_id}`                  | Query params     | Export all user data in the specified `fmt` (default `"json"`). Implements GDPR Article 20 (data portability).                                        |
| DELETE | `/user/{user_id}`                    | ---              | Delete all data for a user. Implements GDPR Article 17 (right to erasure). Returns deletion confirmation with counts.                                 |

### Request Models

**ConsentRequest:**

``` json
{
  "user_id": "user_42",
  "purpose": "analytics",
  "ip_address": "192.168.1.10"
}
```

**OutcomeRequest:**

``` json
{
  "user_id": "user_42",
  "session_id": "sess_abc123",
  "protocol_id": "gamma_focus_30m",
  "pre_score": 4.0,
  "post_score": 8.5,
  "biometrics": {"avg_hr": 68, "hrv_rmssd": 42.5}
}
```

**ReportRequest (data collection):**

``` json
{
  "user_id": "user_42",
  "session_id": "sess_abc123",
  "mood": 7,
  "stress": 3,
  "energy": 6,
  "sleep_quality": 8,
  "pain_level": 1,
  "notes": "Feeling noticeably calmer after evening session"
}
```

## Source Files

| Component                  | Location                                   |
|----------------------------|--------------------------------------------|
| Analytics routes           | `src/fluctara/api/v1/analytics.py`         |
| Analytics ORM engine       | `src/fluctara/analytics/orm_engine.py`     |
| Reporting routes           | `src/fluctara/api/v1/reporting.py`         |
| Reporting ORM engine       | `src/fluctara/reporting/orm_reports.py`    |
| Data collection routes     | `src/fluctara/api/v1/datacollection.py`    |
| Data collection ORM engine | `src/fluctara/datacollection/orm_store.py` |
