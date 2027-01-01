<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — analytics and reporting API documentation
-->

# Analytics, Reporting & Data Collection

Session analytics, assessment logs, reporting and data collection.

## `/api/v1/analytics` — Session Analytics

**Module:** `src/fluctara/api/v1/analytics.py` **Prefix:** `/api/v1/analytics`

Track session outcomes, compute user metrics and trends, manage goals, and surface AI-generated insights. All endpoints are backed by the `ORMSessionAnalytics`.

### Dashboard ranges

`GET /metrics`, `GET /metrics/{user_id}` and `GET /users/{user_id}/metrics`
always use the authenticated account. The last path wraps the result in
`metrics`. Pass `time_range` in the query, or in the JSON body of `POST /charts`.

| Range | Rolling window |
|-------|----------------|
| `today` | 24 hours |
| `week` | 7 days |
| `month` (default) | 30 days |
| `quarter` | 90 days |
| `year` | 365 days |
| `all`, `all_time` | Full history |

Each bounded request includes both endpoints, from the UTC cutoff through
request time. The server compares session start times, treating timestamps
without an offset as UTC. Full-history totals include undated records.
Charts require a date. Neither report truncates the caller's history.
Unknown or empty ranges return HTTP 422. The separate progress summary still
uses the newest 100 records in storage order.

### REST Endpoints

For new requests use the account paths below. The older GET forms of
`/metrics`, `/trends`, `/goals` and `/insights` with a trailing
`/{user_id}` still return the signed-in account's data. Omit the user
ID from the JSON body when recording a session or creating a goal.

The metrics, trends and insights reads and the charts request require
Premium or higher. A signed-in account without that access receives HTTP 402.
The optional `target_days` field on goal creation does not change the
stored goal.

| Method | Path                                       | Request Model          | Description                                                                                                                                                                                                                                  |
|--------|--------------------------------------------|------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/sessions/record`                         | `RecordSessionRequest` | Record a completed session. Accepts `protocol_type`, `duration_seconds`, `completed` flag, optional `pre_rating` and `post_rating` (1--10), `biometrics` dict, and `tags` list. A unique `session_id` is generated automatically. A non-empty `biometrics` needs the explicit `PUR-BIOMETRIC` choice (403 `privacy_choice_required` without it, since 2026-11-19, also on the `/api/v3/analytics` path); withdrawing the choice empties the readings of the caller's recorded sessions and keeps the sessions. |
| GET    | `/metrics`                       | Query params           | Return the caller’s total and completed sessions, total and average minutes, and completion fraction for the selected range. |
| GET    | `/history`                       | Query params           | List the caller's session records within the plan's history window. `limit` controls the number returned (1–200, default 50). Returns sessions newest-first.                                                                                                                           |
| GET    | `/trends`                        | Query params           | Compute trend data for a specific `metric` (default `"duration"`). Returns time-series data points suitable for charting.                                                                                                                    |
| POST   | `/goals`                                   | `CreateGoalRequest`    | Create a goal with `goal_type`, `target_value` and `unit`.                                                                                                                |
| GET    | `/goals`                         | ---                    | List the caller's goals, including progress and status.                                                                                                                                                                                    |
| PATCH  | `/goals/{goal_id}`               | Query params           | Update goal progress. Pass `current` (float) as a query parameter to set the current value. 404 if the goal does not exist.                                                                                                                  |
| GET    | `/insights`                      | Query params           | List the caller's insights. `limit` controls the count (1–200, default 10). Insights include personalised observations and protocol recommendations.                                                                                 |
| POST   | `/insights/{insight_id}/dismiss` | ---                    | Dismiss an insight so it is no longer returned. 404 if not found.                                                                                                                                                                            |

### Request Models

**RecordSessionRequest:**

``` json
{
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
  "goal_type": "meditation",
  "target_value": 20.0,
  "unit": "sessions"
}
```

## Session analytics in the compatibility API

The compatibility API keeps the last 10,000 sessions per account in
process memory. Restarting the process clears them. The `all_time` window
covers every retained session. Other windows cover the last 1, 7, 30, 90
or 365 days.

The process accepts up to 64 KiB of UTF-8 JSON per stored record.
The limit includes existing fields when you edit a goal. An oversized
record returns 422 without displacing earlier entries. The goal and
insight histories each have their own 10,000-entry limit.

Only operators can read `GET /api/v3/analytics/status`. It reports the number
of accounts with sessions, retained sessions and goals across all accounts
in the serving process. The route returns HTTP 401 without authentication
and HTTP 403 for other signed-in accounts. Each account can still read its
own history at `GET /api/v3/analytics/sessions/history/{user_id}`.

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

## Chakra assessment sessions

The compatibility routes under `/api/v1/analytics/session` hold records
in one server process. Restarting the server clears these sessions.
The signed-in account owns each assessment. A missing or unowned session
returns 404. Parameters below are query parameters except for biofeedback.

- `POST /start` opens an assessment with optional `preset_id` and `goal`.
- `GET /{session_id}` returns the current session and retained logs.
- `POST /{session_id}/log/frequency` records a positive `carrier_freq`
  and nonnegative `beat_freq`. Both must be finite.
- `POST /{session_id}/log/chakra` records a `chakra_num` from 1 to 7.
  Both frequency and chakra entries accept a finite, nonnegative
  `duration_secs` that defaults to zero.
- `POST /{session_id}/log/scpn` records `layers` in order. Separate
  integers with commas and leave no empty entries.
- `POST /{session_id}/log/biofeedback` requires the `PUR-BIOMETRIC`
  choice. Send `hrv_coherence`, optional `arousal` and optional
  `brain_state` in the JSON body. Both readings must be finite JSON
  numbers. Withdrawing consent removes biofeedback entries even after
  closure and preserves other logs.
- `POST /{session_id}/end` saves the final result with optional `rating`,
  `notes` and `outcomes`. Avoid private details in URL parameters.
  Only the first completion succeeds. Subsequent completion and log
  requests return 409. The final result remains readable.

## `/api/v1/reporting` — Reporting & Compliance

**Module:** `src/fluctara/api/v1/reporting.py` **Prefix:** `/api/v1/reporting`

Record owner-scoped report requests, schedules, and regulatory submissions backed by `ORMReportStore`. No report document is compiled and no compliance rule is evaluated on these endpoints: each report record carries `status: "requested"` and `content_status: "not_generated"`, and `tenant_id` acts only as a free-text label filter within the authenticated caller's own records.

### REST Endpoints

| Method | Path                                  | Request Model       | Description                                                                                                                                                                     |
|--------|---------------------------------------|---------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/types`                              | ---                 | List available report types (`"summary"`, `"compliance"`, `"clinical"`, `"operational"`).                                                                                       |
| POST   | `/reports`                            | `ReportRequest`     | Record an owner-scoped report request (`status: "requested"`, `content_status: "not_generated"`, no export unit charged). Specify `report_type`, optional `title`, `tenant_id`, and `metadata` dict. |
| GET    | `/reports`                            | Query params        | List reports owned by the caller, optionally filtered by `tenant_id`. `limit` controls pagination (1–500, default 20).                                                          |
| GET    | `/reports/{report_id}`                | ---                 | Retrieve a single report by ID. 404 if not found.                                                                                                                               |
| POST   | `/schedules`                          | `ScheduleRequest`   | Create a recurring report schedule. Specify `report_type`, `frequency` (e.g. `"daily"`, `"weekly"`, `"monthly"`), and `tenant_id`.                                              |
| GET    | `/schedules`                          | Query params        | List report schedules, optionally filtered by `tenant_id`.                                                                                                                      |
| GET    | `/schedules/{schedule_id}`            | ---                 | Retrieve a single schedule by ID. 404 if not found.                                                                                                                             |
| PATCH  | `/schedules/{schedule_id}/toggle`     | ---                 | Toggle a schedule between active and paused. 404 if not found.                                                                                                                  |
| DELETE | `/schedules/{schedule_id}`            | ---                 | Delete a report schedule. 404 if not found.                                                                                                                                     |
| POST   | `/submissions`                        | `SubmissionRequest` | Create a regulatory submission record for an owned report. Specify `report_id`, `authority` (e.g. `"FDA"`, `"EMA"`), and optional `notes`. 404 if the report does not exist.    |
| POST   | `/submissions/{submission_id}/submit` | ---                 | Mark a submission as officially submitted. 404 if not found.                                                                                                                    |
| PATCH  | `/submissions/{submission_id}/status` | Query params        | Update submission status (e.g. `"under_review"`, `"approved"`, `"rejected"`). Pass `status` as a query parameter. 404 if not found.                                             |
| GET    | `/submissions`                        | Query params        | List submissions, optionally filtered by `report_id`.                                                                                                                           |
| GET    | `/submissions/{submission_id}`        | ---                 | Retrieve a single submission by ID. 404 if not found.                                                                                                                           |
| GET    | `/dashboard`                          | Query params        | Count caller-scoped reports (`total_reports`, `tenant_id`), optionally filtered by `tenant_id`.                                                                                 |

### Request Models

**ReportRequest:**

``` json
{
  "report_type": "compliance",
  "title": "Q1 2026 Outcomes",
  "tenant_id": "clinic_north",
  "metadata": {"quarter": "Q1", "year": 2026}
}
```

**ScheduleRequest:**

``` json
{
  "report_type": "operational",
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

## `/api/v1/data` — Data Collection

**Module:** `src/fluctara/api/v1/datacollection.py` **Prefix:** `/api/v1/data`

All operations use the signed-in account. The Data & GDPR panel uses the
same routes to manage consent, submit reports, export and delete records.
Deletion leaves the account intact.

A non-empty `biometrics` object requires a separate `PUR-BIOMETRIC`
choice (403 `privacy_choice_required` without it). Withdrawal clears
the readings and keeps the outcomes. All nested numbers must be finite.
Quoted scores or ratings and boolean values in numeric fields return 422.

### REST Endpoints

| Method | Path | Request Model | Description |
| --- | --- | --- | --- |
| POST | `/consent/grant` | `ConsentRequest` | Record a purpose and optional client-supplied IP address. |
| POST | `/consent/revoke` | `ConsentRequest` | Revoke every active grant for the purpose. Returns 404 if none is active. |
| GET | `/consent` | --- | List active and revoked grants. |
| GET | `/consent/check/{purpose}` | --- | Return `has_consent` for this purpose. |
| POST | `/outcomes` | `OutcomeRequest` | Record an outcome for a session and protocol. Optional scores must be finite JSON numbers. |
| GET | `/outcomes` | Query params | List outcomes with a `limit` of 1–200 (default 50). |
| POST | `/reports` | `ReportRequest` | Submit optional integer ratings for mood, stress, energy and sleep quality (1–10) and pain level (0–10), with optional notes and session ID. |
| GET | `/reports` | Query params | List reports with a `limit` of 1–200 (default 50). |
| GET | `/export` | Query params | Return all consents, outcomes, reports and data points as JSON. The `fmt` label defaults to `json` and does not convert the response. |
| DELETE | `/user` | --- | Erase these four collections. Return `deleted`, `user_id` and `consent_proofs_retained`. A minimal proof of each consent remains for three years without the IP address. |

### Request Models

**ConsentRequest:**

``` json
{
  "purpose": "analytics",
  "ip_address": "192.168.1.10"
}
```

**OutcomeRequest:**

``` json
{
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
| Reporting reference suite  | `src/fluctara/reporting/suite.py`          |
| Data collection routes     | `src/fluctara/api/v1/datacollection.py`    |
| Data collection ORM engine | `src/fluctara/datacollection/orm_store.py` |

## Reference Reporting Suite

`fluctara.reporting.suite` provides the standalone, non-persistent `ReportingSuite` reference model (not wired to `/api/v1/reporting`, which uses `ORMReportStore`). It lists unevaluated rule checklists (`passed=None` with `NOT_EVALUATED_REASON`) for `soc2`, `hipaa`, `gdpr`, `data_residency`, and `custom` reports, returns detached deep copies from `generate_report()`, `create_schedule()`, and `create_submission()`, rejects boolean limits in `list_reports()`, requires non-blank `tenant_id` on schedules and non-blank `authority` on submissions, refuses resubmission of decided (`approved`/`rejected`) submissions, and maintains consistent `submitted_at`/`response_at` timestamps across status transitions.
