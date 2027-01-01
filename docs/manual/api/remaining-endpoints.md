<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Additional API domains
-->

# Additional API Domains

This page covers API endpoints for domains not detailed in their own
reference pages. The routes exchange JSON. Each section gives its API
prefix and the validation rules for its requests.

The list routes of `/api/v1/expansion/sessions`, `/api/v1/immersive/sessions`, `/api/v1/knowledge/search` (query and body; in the body a JSON boolean is refused), `/api/v1/protocolgen/blueprints` and `/outcomes`, `/api/v1/voiceai/voice/history` and `/api/v2/closedloop/history/adaptations` and `/signatures` take `limit` 1–200 (their defaults are unchanged) and answer 422 outside it. Since 2026-11-24; a bare integer used to return every item for `0` or drop items for a negative value, and on a database-backed store `-1` read every row.

## How long compatibility records last

The routes below keep records in the server process that handles the
request. A restart clears them. A different worker can have a different
history. Save any result you need to keep before starting more sessions.
These limits apply to the listed compatibility routes only. The persistent
APIs have their own storage policies.

Unless a different limit is listed, each signed-in account can keep
**16 records of each kind**. Adding a seventeenth record removes the
oldest record in that set. Reading a record leaves its place unchanged.
Replacing a record makes it the newest. When a parent expires, its
dependent records can also expire, including contributions from other
accounts. An expired ID behaves like an unknown ID on the same route.

Variable records have a **64 KiB** limit (65,536 bytes). The server measures
the proposed JSON in UTF-8, including retained fields on a partial
update. A batch can contain several such items. A size refusal returns
HTTP 422 and leaves the previous record and its place intact. Existing
validation, access, consent and capacity checks still apply.

### Sessions and personal settings

- `/api/v2/protocols` keeps 16 session IDs. Under `/api/v2/phase14`, the
  current session holds up to 16 named biofeedback sources. A new source
  beyond that limit returns 422. Updating a known source remains possible.
- `/api/v3/mobile` keeps push tokens for 16 devices, `/api/v3/spatial` keeps
  16 scenes and `/api/v3/content` keeps 16 playlists. The content play
  history still holds 200 entries. The native mobile registry is separate.
- `/api/v3/localization` keeps one merged profile. Under `/api/v3/i18n`,
  an account has one preferences record and up to 16 accessibility profiles.
  A preference pointing to a retired profile loses that reference. The
  shared catalogue keeps 16 translations across languages and 16 ARIA
  configurations per writer. A replacement counts against the latest
  writer. Shortcut IDs come from the built-in list. Erasing an account
  restores the defaults for shortcut fields it last changed.
- `/api/v3/notifications` keeps one set of preferences and 16 alert rules.
  Operator templates and escalation policies keep their separate limits.

### Measurements and histories

- `/api/v2/eeg` keeps the latest simulated reading and running totals during
  recording, then the latest summary. `/api/v2/effectiveness` keeps one
  baseline and 16 session scores. Recalculating a score replaces that ID.
  `/api/v2/gamma` keeps one current session and 50 completed summaries.
- `/api/v5/genus` keeps 16 recent session records. Completing a retained
  session refreshes its place. The counts of starts and completions since
  enrolment survive the loss of older details. An expired completion link
  returns 404.
- `/api/v3/xr` and `/api/v3/webxr` each keep 16 sessions, 16 hosted rooms
  and 16 guest memberships per account. A seventeenth guest membership frees
  the guest’s place in the oldest room. Room expiry ends all visits. XR
  keeps the latest 16 spatial audio sources per session. The fixation
  count and total duration remain until withdrawal, erasure or session expiry.
- `/api/v3/advanced-ai` learns goal averages from the last 16 session
  outcomes. Its chat history keeps 200 messages. `/api/v3/analytics`
  keeps up to 10,000 entries in each session, goal and insight history.
  `/api/v3/wellness-ai` keeps 10,000 points. A batch with an oversized
  stored point fails before the first point is added.
- `/api/v3/ai-gen` retains the existing ceilings of 500 blueprints, 100
  templates and 2,000 outcomes. `/api/v3/data` accepts up to 10,000
  outcomes. These routes return 409 at capacity and preserve earlier items.

### Studies and reports

- `/api/v3/clinical-cert` keeps separate windows for trials and submissions.
  `/api/v3/clinical` keeps 16 each of studies, participants, adverse events,
  compliance records and audit entries. Each compliance record keeps 16
  requirements. A study's enrolment count reflects retained participants.
- `/api/v3/research` keeps 16 each of studies, researchers, institutions,
  participants, review board submissions and publications per account.
  A study keeps 16 collaborators. Each participant keeps 16 adverse events
  and 16 data points. Expiring a participant removes their points.
  `/api/v3/research-core` keeps 16 studies with up to 16 participants
  per study. Study expiry removes its enrolments.
- `/api/v3/reporting` keeps 16 each of reports, schedules and submissions.
  When a report expires, submissions that depend on it go with it.

### Organisations and catalogues

- The simulated `/api/v3/tenant` and `/api/v3/sdk` services check the
  plan's member, clinician or patient limit first. A higher plan still
  shares the process limit of 16 per account for each kind. This covers
  tenants, members, tenant audit entries, organisations, licences,
  clinicians and patients. A tenant keeps 16 domains and a patient keeps
  16 recent outcomes alongside the total number of completed sessions.
  Removing a tenant or organisation releases its dependent records.
  A clinician's patients expire with the clinician.
- `/api/v3/marketplace` keeps 16 each of developer profiles, plugins,
  installations, reviews, collections and later additions to collections.
  Each plugin keeps 16 versions. A retired plugin releases its slug and
  leaves collections, install lists and reviews. Counts and average ratings
  reflect retained records. The creator owns a shared collection for
  retention purposes, even when another account adds a plugin.

### Groups and collaboration

- `/api/v3/cloud` keeps 16 backups, 16 shared protocols and 16 ratings
  per account. A new rating for the same protocol replaces the earlier one.
- `/api/v3/community` keeps 16 each of outgoing follows, protocols,
  downloads, likes, ratings, hosted sessions, guest memberships, challenges
  and challenge enrolments. Repeating a like or download keeps its original
  place. Totals count the retained votes and downloads. A new member must
  fit within the 64 KiB limit of the updated group session or challenge.
  Group chat keeps 1,000 messages per room and 1,000 per sender across
  rooms. Either limit can remove an older message.
- `/api/v3/collab-msg` keeps 16 each of created channels, explicit joins,
  invitations sent after creation, pins, reactions, typing markers and
  notification preferences. The latest presence replaces the previous one.
  Each sender can retain 50 messages across channels, enough for a full
  search page. Editing a message refreshes its place. Expiry removes its
  pins and reactions. Channel expiry also removes the channel's messages.
- `/api/v3/gamification` keeps 16 outgoing friend requests and 16 challenge
  enrolments per participant. Friendship requires two retained requests.

## Body atlas catalogue

The symbolic reference at `/body-atlas` uses `evidence_class` on each
chakra (`esoteric_tradition`) and meridian (`cultural_tradition`).
The app selects the window using the saved time zone or, if absent, the
browser clock. It sends no body readings and offers no personal advice.

Both `/api/v1/atlas` and `/api/v1/body-atlas` serve the same authenticated
catalogue. These are traditional reference labels for browsing.

- Read `GET /meridians` and follow each ID to `GET /meridians/{meridian_id}`.
  Filter `GET /acupoints` by ID or abbreviation, ignoring case.
  Both `?meridian=lung` and `?meridian=LU` return the same reference points.
  The extra codes `CV` and `GV` also work. An unknown filter returns an
  empty list. Omit the filter to read all reference points.
- Read `GET /active-meridian?hour=23` for the traditional clock.
  The hour defaults to noon and wraps modulo 24. Each two-hour window
  includes its start and excludes its end, even across midnight.
- Read `GET /chakras`, follow `GET /chakras/{chakra_id}` or use
  `GET /scpn-mapping/{layer}` for layers 1 through 16. Unknown IDs and
  unmapped layers return 404.

## Mobile quick timer and registration

Open `/static/mobile/index.html` over HTTPS or on localhost. Choose a
5, 10 or 15 minute preset or enter 1 to 3599 seconds. Pause and resume
keep the remaining time. Reset restores the selected duration. Keep the
page open during a countdown. Reloading starts a fresh timer. The timer
does not play audio, collect sensor data or deliver push notifications.

Wait for the offline confirmation before disconnecting. The service worker
covers only `/static/mobile/` and caches five public timer files. The
dashboard and API require a connection. The authenticated
`/api/v3/mobile-pwa` routes expose the same manifest, worker and presets
at `/manifest.json`, `/service-worker.js` and `/quick-session`.

Send a signed `POST /api/v3/mobile-pwa/register-device` with `device_id`
(1 to 256 characters), `platform` (`ios`, `android` or `web`) and an
optional `push_token` (1 to 4096 characters). Blank values and unknown
fields return 422. Reuse the same account, platform and client ID to
replace a token. Omitting the token or sending null clears it. The native
registry stores the token and returns it to the owner through
`GET /api/v1/mobile/device/user`. Use the returned `registration_id` as
the native device ID. A conflicting device owner returns 404.

## Immersive journeys and sessions

Use `GET /api/v1/immersive/journeys` to discover the catalogue and
`GET /api/v1/immersive/journeys/{journey_id}` to read its waypoints.
Concurrent requests share one catalogue per server process. Refresh IDs
after a restart. A missing journey returns 404.

Send `POST /api/v1/immersive/sessions/start` with an optional journey
reference and optional `spatial` and `noise` objects. Nested numbers must
be finite. Invalid settings return 422 before the session is stored.
For example, `{"noise":{"color":"pink"},"spatial":{"azimuth":45}}`
stores settings without rendering audio. To preview them separately, send
the individual objects to `POST /api/v1/immersive/noise/generate` and
`POST /api/v1/immersive/spatial/compute`. The noise preview reports sample
count, RMS and peak. The spatial preview reports gains and interaural
differences in microseconds and decibels.

`GET /api/v1/immersive/sessions` returns the caller's latest 20 sessions
by default. `POST /api/v1/immersive/sessions/{session_id}/stop` sets
the end time and keeps the session listed. Unknown and foreign IDs both
return 404. Sessions live in memory in the process that created them.

## Cloud sessions and protocol visibility

Under `/api/v3/cloud`, call `POST /login` with a bearer token and an empty
JSON object. The token identifies the account. Use `GET /status` to check
the session. After `POST /logout`, log in again to access backups, share
a protocol or rate one.

`POST /backup` stores session data in process memory. The `encrypted` field
echoes the request only. This service provides no encryption or remote sync.
`GET /backups` returns the account's most recent entries in insertion order.
Account erasure removes the session, backups, shared protocols and ratings
from the serving process. Restarting that process clears all accounts' data
in this compatibility service.

`POST /protocols/share` defaults to `public`. Only public protocols appear in
`GET /protocols/browse`, which filters by goal before pagination and omits
owner IDs. For `private` and `friends`, only the owner can rate the protocol.
This service has no friend list. Other accounts receive the same 404 from
`POST /protocols/rate` as for an unknown ID. Each new score from 1 to 5
replaces that account's previous score. Only operators can read aggregate
counts and ratings through `GET /insights`.

## Expansion sessions

Use `GET /api/v1/expansion/protocols` to find valid protocol IDs.
`GET /api/v1/expansion/protocols/{protocol_id}` returns one catalogue
entry or 404. To preview its parameters, send
`POST /api/v1/expansion/protocols/{protocol_id}/params` with the query
parameter `intensity` between 0 and 1 inclusive. The default is 0.5.
The endpoints of this interval select the lower and upper band edges.
For an unknown ID the preview retains its previous response, HTTP 200
with `{"error":"unknown protocol"}`.

Start a session with `POST /api/v1/expansion/sessions/start` and a body
such as `{"protocol":"pain_gate","config":{"adaptive":true}}`. Use a
catalogue ID and an optional configuration object. Numbers must be finite
at every depth. Empty or unknown IDs, invalid configuration numbers and
out-of-range preview intensities return 422.

Under `/api/v1/expansion/sessions/{session_id}`, send `POST /pain` or
`POST /anxiety` with a numeric score from 0 to 10, for example
`{"score":4.5}`. Boolean values and quoted numbers return 422 and leave
both histories unchanged. Use `POST /stop` with the optional `notes`
query parameter to save the end time and notes. A repeated stop replaces
both. Read that session with GET or list your sessions, newest first,
with `GET /api/v1/expansion/sessions`. Missing and foreign session IDs
both return 404. The authenticated account owns the stored records.

The Python `ExpansionSuite` also returns independent snapshots in memory. Editing a returned configuration, score history or catalogue entry leaves stored data unchanged. Fetch the session again to see later updates.

## Session blueprint timing

`POST /api/v1/protocolgen/blueprints`, `POST /quick-generate` and
`POST /generate-preset` use the same schedule. The generator rounds each
cumulative stage boundary to the nearest second, rounding half seconds up.
For example, a 103-second focus plan has stages of 10, 26, 26, 31 and 10
seconds. A short plan can contain zero-second stages.

Legacy minute inputs are converted to whole seconds first. Stage order
and explicit zero weights are preserved. Empty templates, all-zero
templates and invalid weights return HTTP 422 on creation or reuse.
Existing saved plans keep their original durations.

## Collaboration & Messaging

**Module:** `src/fluctara/api/v1/collab.py` **Prefix:** `/api/v1/collab` — 28 endpoints

| Method | Path                                              | Description                                                                                                                                                     |
|--------|---------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/channels`                                       | Create a channel (`ChannelRequest`: name, `channel_type` public, announcement, private or direct, topic); the caller is its creator and only member             |
| GET    | `/channels`                                       | List the channels the caller belongs to                                                                                                                         |
| GET    | `/channels/{channel_id}`                          | Get a channel the caller may read (open channels: anyone; private and direct: members), with its members and pending invitations                                |
| POST   | `/channels/{channel_id}/join`                     | Join an open channel, or a private or direct one with a pending invitation, which joining consumes; otherwise 404                                               |
| POST   | `/channels/{channel_id}/invitations`              | A member invites `user_id` into a private or direct channel (a direct channel holds two people); 400 for an open channel or someone already a member or invited |
| DELETE | `/channels/{channel_id}/invitations/{invitee_id}` | Withdraw a pending invitation; the inviter or the creator only                                                                                                  |
| DELETE | `/channels/{channel_id}/members/{member_id}`      | The creator removes another member from a private channel; the removed member needs a new invitation to return                                                  |
| GET    | `/invitations`                                    | The caller's pending invitations: channel id, name, type and inviter                                                                                            |
| POST   | `/channels/{channel_id}/leave`                    | Leave a channel                                                                                                                                                 |
| POST   | `/channels/{channel_id}/archive`                  | Archive a channel; its creator only                                                                                                                             |
| PATCH  | `/channels/{channel_id}/topic`                    | Set the topic (`topic` query parameter); members only                                                                                                           |
| POST   | `/messages`                                       | Send a message (`MessageRequest`); members only                                                                                                                 |
| PATCH  | `/messages/{message_id}`                          | Edit a message; its author only                                                                                                                                 |
| DELETE | `/messages/{message_id}`                          | Delete a message; its author only                                                                                                                               |
| GET    | `/channels/{channel_id}/messages`                 | The channel's newest messages first; `limit` 1–200 (default 50), every stored message considered                                                                |
| POST   | `/messages/{message_id}/reactions`                | Add a reaction (`ReactionRequest`)                                                                                                                              |
| DELETE | `/messages/{message_id}/reactions`                | Remove a reaction (`emoji` query parameter)                                                                                                                     |
| POST   | `/messages/{message_id}/pin`                      | Pin a message; members only                                                                                                                                     |
| POST   | `/messages/{message_id}/unpin`                    | Unpin a message; members only                                                                                                                                   |
| GET    | `/search`                                         | Messages containing `query` in channels the caller may read, newest first; `limit` 1–100 (default 20)                                                           |
| POST   | `/presence`                                       | Update the caller's presence (`PresenceRequest`)                                                                                                                |
| GET    | `/presence`                                       | Presence of the caller and the people sharing a channel with them, or of one `user_id` (offline when not shared)                                                |
| POST   | `/channels/{channel_id}/typing`                   | Set the caller's typing indicator                                                                                                                               |
| DELETE | `/channels/{channel_id}/typing`                   | Clear the caller's typing indicator                                                                                                                             |
| GET    | `/channels/{channel_id}/typing`                   | Who is typing in a channel the caller may read                                                                                                                  |
| POST   | `/notifications/prefs`                            | Set the caller's notification preference for a channel                                                                                                          |
| GET    | `/notifications/prefs/{channel_id}`               | The caller's preference for one channel                                                                                                                         |
| GET    | `/notifications/prefs`                            | The caller's notification preferences                                                                                                                           |

## fNIRS (Functional Near-Infrared Spectroscopy)

**Module:** `src/fluctara/api/v1/fnirs.py` **Prefix:** `/api/v1/fnirs` — 24 endpoints

| Method | Path                               | Description                                           |
|--------|------------------------------------|-------------------------------------------------------|
| POST   | `/device/connect`                  | Connect fNIRS device (`ConnectDeviceRequest`)         |
| DELETE | `/device/{device_id}/disconnect`   | Disconnect device                                     |
| GET    | `/device/{device_id}/status`       | Device status                                         |
| GET    | `/device/list`                     | List connected devices                                |
| GET    | `/device/supported`                | List supported fNIRS devices                          |
| POST   | `/session/start`                   | Start fNIRS session (`StartSessionRequest`)           |
| POST   | `/session/{session_id}/stop`       | Stop session                                          |
| GET    | `/session/{session_id}`            | Get session details                                   |
| GET    | `/session/active`                  | List active sessions                                  |
| POST   | `/analyze/hemodynamics`            | Analyse hemodynamic response (`HemodynamicsRequest`)  |
| POST   | `/analyze/signal-quality`          | Assess signal quality (`SignalQualityRequest`)        |
| POST   | `/analyze/activation`              | Cortical activation analysis (`ActivationRequest`)    |
| POST   | `/analyze/laterality`              | Hemispheric laterality index (`LateralityRequest`)    |
| POST   | `/training/start`                  | Start neurofeedback training (`StartTrainingRequest`) |
| POST   | `/training/{training_id}/feedback` | Process training feedback (`FeedbackRequest`)         |
| POST   | `/training/{training_id}/end`      | End training session                                  |
| GET    | `/protocols`                       | List fNIRS protocols                                  |
| GET    | `/protocols/{protocol_id}`         | Get protocol details                                  |
| POST   | `/fusion/analyze`                  | Multimodal data fusion (`FusionRequest`); needs `PUR-BIOMETRIC` since 2026-11-19 |
| POST   | `/fusion/validate`                 | Validate fusion pipeline (`FusionRequest`); needs `PUR-BIOMETRIC` since 2026-11-19 |
| POST   | `/mapping/activation`              | Create activation map (`ActivationMapRequest`)        |
| POST   | `/mapping/heatmap`                 | Create heatmap visualisation (`HeatmapRequest`)       |
| GET    | `/regions`                         | List brain regions of interest                        |
| GET    | `/info`                            | fNIRS system information                              |

**Hemodynamics.** `/analyze/hemodynamics` converts two-wavelength intensity changes to ΔHbO, ΔHbR and ΔHbT (µM) with the modified Beer-Lambert law: ΔOD = −log₁₀(I/I₀) and Prahl's decadic molar extinction coefficients (omlc.org, cm⁻¹/M ÷ 1000) at 660, 695 (interpolated), 730, 760, 830, 850 and 940 nm — every wavelength of the supported devices, listed by `/wavelengths` as `supported_wavelengths_nm`. Another wavelength returns `error: unsupported_wavelength` rather than a guessed coefficient. `coe` is the cerebral oxygen exchange of Kato (2004), (ΔHbR − ΔHbO)/√2 in µM. Neurofeedback protocols that train a decrease (`stress_reduction`: HbR; `relaxation`: HbT) count a fall below the baseline as success; feedback reports `target_direction`. Until 2026-11-19 the 660, 695, 730 and 830 nm devices used guessed coefficients (660 nm HbO 4.4× too high), optical density used a natural logarithm, `coe` was ΔHbO/ΔHbT (unbounded as ΔHbT approached 0), and decrease protocols rewarded a rise.

**Biometric choice.** `/session/start`, `/training/start` and `/training/{id}/feedback` record brain readings, so they need the explicit `PUR-BIOMETRIC` choice and otherwise answer 403 `privacy_choice_required` (reason `missing_grant`). Withdrawing `PUR-BIOMETRIC` deletes the account's recording sessions and neurofeedback trainings (`RET-BIOMETRIC`); connected-device records are equipment and stay. Until 2026-11-19 these routes stored readings without checking the choice and kept them after a withdrawal. `POST /analyze/hemodynamics` and `POST /analyze/signal-quality` analyse supplied intensities and keep nothing, but the intensities are brain readings too, so they need the same choice (since 2026-11-21); their `GET` forms analyse a fixed example and stay open. `POST /mapping/activation` and `POST /mapping/heatmap` map supplied values that may be brain readings and keep nothing, so they need the same choice too (owner decision 2026-12-16); their `GET` forms map a fixed example and stay open.

`POST /api/v1/fnirs/analyze/activation` compares baseline and current readings. `POST /api/v1/fnirs/analyze/laterality` compares left and right readings. Both require `PUR-BIOMETRIC` even though they store no readings. Their `GET` examples use fixed values and remain available without a grant.

## Wellness Values

**Module:** `src/fluctara/api/v1/wellnessai.py` **Prefix:** `/api/v1/wellnessai` — 22 endpoints

**Consent and withdrawal.** Both versions require the signed-in account's explicit `PUR-BIOMETRIC` choice to record individual or batched ratings, read history, or derive a dashboard, summary, trend, pattern, trajectory or quick action from saved points. This includes the v1 path aliases. Supplying personal features, indicators, current state or preference data also requires a grant. A refused request returns HTTP 403 with `privacy_choice_required`. Catalogues, calculations with no personal values or saved history, and the refusal to score a crisis remain available without this choice.

The standalone panel checks permission before uploading a rating. Its prediction and risk examples use neutral defaults. Daily insights use the entered rating. Withdrawal through `POST /api/v1/privacy/consent/withdraw/PUR-BIOMETRIC` or a negative biometric choice clears the account's complete v1 series and its v3 records in the serving process, including metadata. A later grant starts with empty history. Separate activity counters such as completed lessons are unchanged.

Recorded wellness values per account (ORM `GenericStore`, engine `wellnessai`), direction-aware trends, fixed-weight scores and suggestions. Nothing here is learned: the prediction and burnout/relapse "risk" scores are weighted sums of supplied values with hand-chosen weights, not fitted to data and not clinical assessments (`src/fluctara/wellness/fixed_weight_rules.py`). Crisis risk is never scored. Trends and extrapolations reuse the predictive-health rules over 0–10 self-ratings (`src/fluctara/wellness/self_ratings.py`). The `/api/v3/wellness-ai` compatibility routes follow the same rules.

| Method | Path | Description |
|--------|------|-------------|
| POST | `/data/record` | Record one value (`metric` ≤ 64 characters, value within ±1 000 000). Each account keeps its latest 10 000 values. |
| POST | `/data/batch` | Record up to 500 values, each with an ISO-8601 `timestamp` or now. |
| GET | `/data/history` | Latest recorded values (`limit` 1–1000), optionally of one `metric`. |
| POST | `/predict` | Fixed-weight scores of the supplied `features` for each type; 400 for an unknown type. Each result has `method` and `basis`, no confidence. |
| POST | `/predict/trajectory` | Extrapolates the caller's own recorded values of each type over `days_ahead` (1–30), clamped to 0–10; types without 3 values spanning a day are listed in `insufficient_history`. |
| GET | `/predict/types` | Score types with the method and basis. |
| POST | `/risk/assess` | Fixed-weight burnout or relapse score from `indicators` (0–10). `crisis` is refused with 400 and crisis contacts. |
| GET | `/risk/types` | `burnout`, `relapse`; `not_scored`: `crisis`. |
| POST | `/risk/monitor` | Burnout and relapse scores for the supplied indicators. |
| POST | `/recommendations` | Recommendations whose goals overlap the requested ones and fit `available_time` (0–1440); `priority` is the share of goals served. |
| GET | `/recommendations/goals` | Recommendation goals. |
| GET | `/recommendations/interventions` | The recommendation library. |
| POST | `/trends` | Direction-aware trend per metric over `window_days` (1–90): `improving`/`declining` for rated wellbeing (rising stress or anxiety is `declining`), `rising`/`falling` for other metrics, with `change_pct`, slope and R². |
| GET | `/patterns/{metric}` | Weekday averages once a metric has seven values. |
| POST | `/insights/daily` | Suggestions for supplied values that cross fixed thresholds. |
| GET | `/insights/summary` | Suggestions for the caller's latest values. |
| GET | `/dashboard` | Tracked metrics, latest values and the recorded span in days. |
| GET | `/dashboard/{path_user_id}` | The caller's dashboard; the path segment is ignored. |
| GET | `/data/{path_user_id}/history` | The caller's history; the path segment is ignored. |
| GET | `/insights/{path_user_id}/summary` | The caller's insight summary; the path segment is ignored. |
| GET | `/patterns/{path_user_id}/{metric}` | The caller's patterns; the path segment is ignored. |
| GET | `/model/info` | Score types, features, recommendation types, levels, `method` and `basis`. |

## Therapy

**Module:** `src/fluctara/api/v1/therapy.py` **Prefix:** `/api/v1/therapy` — 24 endpoints

Scripted sessions, an exercise library, template content, questionnaires, a therapy profile and mood entries. Replies are templates and text analysis is word lists; nothing here is a language model or a therapist, and nothing diagnoses.

**Therapy status.** `GET /api/v3/therapy/status` counts only the signed-in
account's open sessions (`active_sessions`) and stored profile
(`total_profiles`, either 0 or 1). Ending a session lowers the active
count and leaves the profile in place. HTTP requests require authentication.
Direct Python calls to `get_therapy_status(store)`, `count_active_sessions()`
and `count_profiles()` without a user ID return zero for both counts.
Pass the signed-in user's ID to obtain that account's counts.

**Mood and questionnaires.** Both `/api/v1/therapy` and `/api/v3/therapy`
require an active `PUR-BIOMETRIC` choice for logging and reading mood,
weekly summaries, questionnaire scoring and progress. A refusal returns
403 with `privacy_choice_required`. The v3 user segment still selects only
the signed-in account. Profiles stay usable and v1 returns an empty
`mood_entries` list without consent, including after a profile edit.

Declining or withdrawing clears mood entries, notes, activities, answers
and saved results. Preferences and conversations remain. Browsing
questionnaires, exercises and crisis resources needs no biometric choice.

The v3 session API keeps the full session ID. New session audit events
store its unique suffix under the therapy session resource type. Prefix
that suffix with `sess_` to match it to a session.

**Exercise recommendations.** For `POST /api/v1/therapy/interventions/recommend`,
omit `emotional_state` and `context` to browse by framework. The default state is
neutral. Explicitly reporting a state, including neutral, or supplying nonempty
context requires `PUR-BIOMETRIC` consent. The v3 compatibility route
`POST /api/v3/therapy/interventions/recommend` accepts an empty `emotional_state`
object for browsing. Nonempty state or context requires the same consent.
V3 selects by framework alone. Neither route stores these reports.

**Questionnaires** (`src/fluctara/wellness/questionnaires/`) are scored by their developers' published rules. PHQ-9 (Kroenke, Spitzer & Williams 2001) and GAD-7 (Spitzer et al. 2006) are offered with their original wording, which may be reproduced without permission. PHQ-9 bands: 0–4 minimal, 5–9 mild, 10–14 moderate, 15–19 moderately severe, 20–27 severe; any answer above zero on item 9 adds the `self_harm_thoughts_reported` flag and crisis contacts whatever the total. GAD-7 bands: 0–4 minimal, 5–9 mild, 10–14 moderate, 15–21 severe. PSS-10 (no permission obtained), the Insomnia Severity Index, WEMWBS and the Pittsburgh Sleep Quality Index (no commercial licence) are listed but not offered; their scoring rules are recorded (PSS-10 reverses items 4, 5, 7 and 8 and has no cut-offs; WEMWBS has no cut-offs; the PSQI's nineteen questions produce seven scored components summing to a global score of 0–21, poor sleep above 5) so results stored earlier are read correctly. The clinical study routes at `/api/v3/clinical` read the same catalogue: an instrument without a licence is published as unavailable and refused with 409 when a study names it as an outcome, an assessment is recorded against it, or a score is requested. They score by the same rules: answers that do not fit are refused with 422, and an answer above zero on PHQ-9 item 9 carries the flag and crisis contacts whatever the total; the validation routes at `/api/v1/clinicalvalidation` score the same way. Their statistics calculators refuse groups or paired differences that do not vary, and a responder rate without pairs or with a threshold at or below zero, with 422 instead of reporting a d or t of 0.

**Crisis support** (`src/fluctara/wellness/crisis_support.py`) lists helplines checked on 2026-09-15 at their sources — Switzerland 143 and 147, Slovakia 0800 800 566, Germany TelefonSeelsorge, Austria 142, United Kingdom and Ireland Samaritans 116 123, United States 988 — emergency numbers (112 in the EU, 144 or 112 in Switzerland, 999 or 112 in the UK, 911 in the US) and the Find A Helpline directory. Self-harm language is recognised by a whole-word English phrase list that errs towards offering help.

| Method | Path | Description |
|--------|------|-------------|
| POST | `/session/start` | Start a scripted session for the caller (`framework`, default `cbt`). |
| POST | `/session/{session_id}/message` | Send `text` (1–4 000 characters) and receive the template reply. Self-harm language raises the crisis level and is answered with crisis contacts for the optional `region` (ISO 3166-1 alpha-2); the answer carries `crisis_support`. 404 for a session the caller does not own. |
| POST | `/session/{session_id}/end` | End the caller's session. |
| GET | `/session/{session_id}` | Return the caller's session. |
| POST | `/analyze/text` | Word-list analysis of `text`: valence, arousal, tone, distortion cues (whole-word phrases) and `crisis_indicated`. `biometrics` sent with the text are echoed and need the explicit `PUR-BIOMETRIC` choice (since 2026-11-19). |
| POST | `/api/v3/therapy/analyze/biometric-fusion` | The v3 route echoes the supplied biometrics. An empty or missing value returns HTTP 400. Supplying readings requires the explicit `PUR-BIOMETRIC` choice. |
| POST | `/interventions/recommend` | Up to four exercises of a framework; a low state keeps only regulation exercises. |
| GET | `/exercises` | The exercise library, optionally filtered by `framework`. |
| GET | `/exercises/categories` | Exercise categories. |
| GET | `/exercises/{exercise_id}` | One exercise. 404 when unknown. |
| POST | `/content/affirmation` | A template affirmation. |
| POST | `/content/journaling` | A template journaling prompt. |
| POST | `/content/meditation` | A template meditation script (1–60 minutes). |
| POST | `/content/reframe` | Reframe prompts for a thought (≤ 4 000 characters) and up to 16 named distortions. |
| GET | `/assessments` | Every questionnaire: `id`, `name`, `full_name`, `construct`, `min`, `max`, `direction`, `available`, `unavailable_reason`. |
| GET | `/assessments/{measure_id}` | The definition: instructions and items (where reproducible), options, reverse items, bands with their basis, safety items, sources and licence. 404 when unknown. |
| POST | `/assessments/{measure_id}/score` | Score `responses` (one integer per item). 404 unknown, 409 when Fluctara may not use the instrument, 422 when the count or a value does not fit. The result has `score`, `band`, `severity`, `item_scores`, `safety_flags`, `bands_basis`, and `crisis_support` when a safety item is positive. |
| GET | `/assessments/{measure_id}/progress` | The caller's results rescored from stored responses by the current rules, with `trend` and `excluded_records`. |
| GET | `/profile` | The caller's therapy profile. |
| PATCH | `/profile` | Replace supplied fields; lists hold at most 32 entries of 256 characters. |
| POST | `/mood/entry` | Record mood, energy and anxiety (1–10) and sleep hours (0–24). |
| GET | `/mood/entries` | The caller's latest entries (`limit` 1–365). |
| GET | `/mood/summary` | Averages of the last `days` (1–365). |
| GET | `/frameworks` | The therapeutic frameworks. |
| GET | `/crisis-resources` | Verified helplines and emergency numbers (`region` optional), the Find A Helpline directory and `verified_on`. |

## Lesson progress

Use `GET /api/v1/education/lessons` to find lesson IDs. Filter with
`category` and `difficulty`. A missing lesson detail retains the legacy
HTTP 200 error object. Completing an unknown lesson returns 404 and leaves
the learner's history unchanged. The legacy ID `intro` resolves to
`intro_brainwaves` for both lookup and completion.

Send `POST /api/v1/education/lessons/{lesson_id}/complete` with an
optional `quiz_score` query parameter. Use a finite fraction from 0 to 1.
Invalid scores return 422. A retry preserves the first completion time.
An explicit new score replaces the previous grade. Omitting it keeps
that grade. Each distinct lesson counts once.

Read `/api/v1/education/progress` for the records and their percentage.
The `/api/v1/education/next` recommendation respects prerequisites.
Learners can complete lessons in a different order. The token determines
the learner even on the older paths with a user ID. Progress stays in the
serving process until account erasure or restart.

## Content Library

**Module:** `src/fluctara/api/v1/content.py` **Prefix:** `/api/v1/content` — 14 endpoints

| Method | Path                                        | Description                                            |
|--------|---------------------------------------------|--------------------------------------------------------|
| GET    | `/items`                                    | List content items (guided sessions, articles, videos); `limit` 1–200 (default 50) |
| GET    | `/items/{content_id}`                       | Get content details                                    |
| GET    | `/categories`                               | List content categories                                |
| GET    | `/featured`                                 | Get featured content                                   |
| POST   | `/items/{content_id}/rate`                  | Rate content (`RateRequest`)                           |
| POST   | `/play`                                     | Record content play event (`PlayRequest`)              |
| GET    | `/history`                        | The caller's playback history. `limit` 1–200 (default 20)     |
| POST   | `/favorites/{content_id}`         | Toggle the item in the caller's favourites                                      |
| GET    | `/favorites`                      | List the caller's favourites                                        |
| GET    | `/recommendations`                | Recommendations for the caller. `limit` 1–200 (default 5) |
| POST   | `/playlists`                                | Create playlist (`CreatePlaylistRequest`)                    |
| GET    | `/playlists`                                | List playlists                                         |
| GET    | `/playlists/{playlist_id}`                  | Get playlist details                                   |
| POST   | `/playlists/{playlist_id}/add/{content_id}` | Add item to playlist                                   |

## Cymatics & Visualisation

See [Cymatics studies](cymatics.md) for the versioned model, input budgets, source
provenance and silence/refusal behaviour.

**Module:** `src/fluctara/api/v1/cymatics.py` **Prefix:** `/api/v1/cymatics` — 7 endpoints

| Method | Path            | Description                                                        |
|--------|-----------------|--------------------------------------------------------------------|
| POST   | `/chladni`      | Generate signed modal study (`ChladniRequest`: m, n, frequency) |
| POST   | `/faraday`      | Generate polar J0 artistic study                                      |
| POST   | `/lissajous`    | Generate Lissajous curve (`LissajousRequest`: freq_x, freq_y, phase)     |
| POST   | `/oscilloscope` | Generate oscilloscope trace (`OscilloscopeRequest`)                |
| POST   | `/spectrum`     | Generate frequency spectrum (`SpectrumRequest`)                    |
| GET    | `/scpn/{layer}` | Get SCPN-mapped cymatics pattern for a specific layer              |
| GET    | `/types`        | List available pattern types                                       |

## Cross-Modal Synchronisation

**Module:** `src/fluctara/api/v1/crossmodal.py` **Prefix:** `/api/v1/crossmodal` — 10 endpoints

| Method | Path                     | Description                                              |
|--------|--------------------------|----------------------------------------------------------|
| POST   | `/register`              | Register a modality (auditory, visual, haptic)           |
| POST   | `/master`                | Set the master clock modality                            |
| POST   | `/update`                | Update phase for a modality                              |
| POST   | `/tick`                  | Advance synchronisation by one tick                      |
| GET    | `/state`                 | Get current synchronisation state                        |
| POST   | `/pattern`               | Apply a named synchronisation pattern                    |
| GET    | `/patterns`              | List available patterns                                  |
| GET    | `/frequencies/schumann`  | Get Schumann resonance frequencies (7.83 Hz + harmonics) |
| GET    | `/frequencies/solfeggio` | Get Solfeggio frequencies                                |
| GET    | `/frequencies/golden`    | Get golden ratio frequency relationships                 |

## Cosmic & Space Weather

**Module:** `src/fluctara/api/v1/cosmic.py` **Prefix:** `/api/v1/cosmic` — 8 endpoints

| Method | Path                 | Description                                    |
|--------|----------------------|------------------------------------------------|
| GET    | `/bodies`            | List celestial bodies                          |
| GET    | `/bodies/{name}`     | Get body details (position, frequency mapping) |
| GET    | `/alignments`        | Current planetary alignments                   |
| GET    | `/frequencies`       | Cosmic frequency mappings                      |
| GET    | `/pulsars/brainwave` | Pulsar-brainwave correlations                  |
| POST   | `/chart`             | Calculate astrological chart (`ChartRequest`)  |
| GET    | `/positions`         | Current planetary positions                    |
| GET    | `/fixed-stars`       | Fixed star conjunctions                        |

**Module:** `src/fluctara/api/v1/spaceweather.py` **Prefix:** `/api/v1/spaceweather` — see [Space Weather & HRV Correlation](spaceweather.md)

| Method | Path       | Description                                                                         |
|--------|------------|-------------------------------------------------------------------------------------|
| GET    | `/current` | Measured estimated Kp and solar wind from NOAA SWPC, or why no measurement exists |

## Community

**Module:** `src/fluctara/api/v1/communitycompat.py` **Prefix:** `/api/v3/community`

Community profiles, a follow graph, a protocol marketplace, group sessions with chat, and community challenges.
Everything is process state and is lost on restart.

**Ending a group session.** Only the host can end a session. Repeating
`POST /sessions/{session_id}/end` leaves it closed. A later
`POST /sessions/{session_id}/start` returns HTTP 403. Participants can still read the transcript or leave. To meet again,
create a new session.

- Under `/api/v3/community`, a late join or chat post returns HTTP 400.
- Under `/api/v1/community`, the first `ended_at` is preserved and a late
  join or message post returns HTTP 404.
- In Python, `GroupSessionManager` keeps the first start and end times.
  Once completed, the session refuses starts, joins and messages with `None`.

- **One like and one rating per account.** A repeated like changes nothing and a repeated rating replaces the
  caller's earlier one, so `likes` and `rating_count` count accounts (ratings before 2026-11-24 were all folded
  in); a JSON boolean is refused as a rating.
- **No account identifier is published.** A challenge leaderboard carried every participant's account id with
  their progress to any signed-in caller; rows now carry the participant's community display name, their
  self-reported progress and `is_you` for the caller, highest progress first. A challenge names its creator by
  display name.
- **`/challenges/user/{id}` answers for the caller**, ignoring the path segment: which challenges an account takes
  part in is its own business.
- **Names come from the profile, not the request.** The routes still accept the standalone client's `user_name`,
  `creator_name` and `host_name` fields and ignore them, so nobody can post in chat, share a protocol or host a
  session under another person's name. Someone without a profile appears as `Member`.
- **Challenge progress is self-reported** and every view says so through `progress_source`; it is bounded at
  1 000 000, and chat keeps the most recent 1000 messages per session.
- **`/status`** counts profiles, protocols, sessions and challenges across the platform, so it requires the
  operator role.

Community profiles remain public to signed-in callers by design: a profile exists only once its owner creates one.

## Research Data Collection

**Module:** `src/fluctara/api/v1/datacompat.py` **Prefix:** `/api/v3/data`

Research consents, self-reported outcomes, an export of the caller's own records, and a delete.

**This is not the privacy record of truth.** Everything here lives in the server process: it is lost on restart,
it is not in the purpose registry, and it is not in the personal-data export or the erasure pipeline. Every answer
carries `storage_note` saying that, the consent routes name `/api/v1/privacy/consent` as the registered record,
and `DELETE /user/{id}` reports `scope: data_collection_records_in_this_process` with
`account_erasure_route: /api/v1/privacy/rights/jobs`; it used to answer a bare `deleted: true` under the heading
"GDPR-compliant deletion of all user-linked data".

`/status`, `/statistics` and `/population/statistics` count across every account that recorded here, so they
require the operator role. The population answer no longer carries `avg_session_duration: 0.0` or an empty
`most_used_protocols`: nothing here records a session or a protocol. Outcomes are bounded per account and their
context maps are flat and bounded.

## Session blueprints

The `/api/v1/protocolgen` routes require authentication. The database
stores blueprints and reports by account. Templates are shared, so keep
personal information out of their stages and descriptions.

| Method | Path | Result |
| --- | --- | --- |
| GET | `/goals` | Catalogue goals and built-in stage counts |
| POST | `/blueprints` | Generate and store a ready plan |
| GET | `/blueprints` | The caller's plans, newest first, default limit 20 |
| GET | `/blueprints/{blueprint_id}` | One plan owned by the caller |
| PATCH | `/blueprints/{blueprint_id}/status` | Set the status using the `status` query parameter |
| GET | `/blueprints/{blueprint_id}/status` | The plan ID and current status |
| POST | `/templates` | Create a shared template |
| GET | `/templates` | List templates, optionally filtered by `goal` |
| GET | `/templates/{template_id}` | One shared template |
| POST | `/outcomes` | Store the caller's session report |
| GET | `/outcomes` | The caller's reports, newest first, default limit 50 |
| GET | `/efficacy/{goal}` | Mean completed self-report score and sample size |
| GET | `/recommendations` | Seven non-custom goals ranked by the caller's scores |

Supply a `goal` and optionally a positive integer `duration_seconds`
(default 1800). A matching `template_id` supplies the goal and stages.
Without a match the generator uses the requested goal's profile or
the relaxation profile if the goal has none. Only this profile path
keeps the supplied metadata.

Template stage durations are relative weights. An omitted weight counts
as one. Weights must be finite, nonnegative numbers with a positive
finite sum. For example, these stages split a 90-second plan into
60 seconds and 30 seconds.

```json
{
  "name": "Two stages",
  "goal": "focus",
  "stages": [
    {"stage": "warmup"},
    {"stage": "plateau", "duration_seconds": 0.5}
  ]
}
```

Cumulative boundaries use the same rounding rule as built-in profiles.
Reading or changing a missing or unowned plan returns 404. A report for
such a plan is still saved with goal `unknown`.

Reports accept a self-rating from 0 to 10 and elapsed time
(`duration_actual`) in nonnegative whole seconds. Only completed
reports contribute to scoring. With no matching reports the score is
5 and confidence is zero. Confidence equals the sample count divided
by 20, capped at one. It measures sample volume and gives no assurance
of clinical benefit. Ties retain catalogue order.

## Protocol Tuning, Blueprints, Scripts and Typed Requests

**Modules:** `aicompat.py` (`/api/v3/ai`), `aigencompat.py` (`/api/v3/ai-gen`), `aicontentcompat.py`
(`/api/v5/ai-content`), `naturallanguagecompat.py` (`/api/v2/natural-language`)

Nothing in these four families learns, predicts or generates. They are catalogues and rules, and each answer
states which:

- **`/api/v3/ai`** adjusts settings towards a catalogue default. See
  [Tuning sessions](#tuning-sessions) for the calculation and storage limits.
- **`/api/v3/ai-gen`** builds private plans from a fixed stage catalogue.
  History includes unfinished sessions. Only completed sessions count toward
  `GET /outcomes/efficacy` and recommendations. Both rank the caller's
  mean self-ratings before rounding to two decimals. Equal means favour the
  alphabetically last goal. Without a completed rating, the summary has no
  winner and the recommendation defaults to relaxation.
  Keep body readings out of `context` and `stage_overrides`. Keys such as
  `heart_rate` return HTTP 422 there. Submit readings in outcome `metrics`
  with explicit `PUR-BIOMETRIC` consent. Withdrawal removes those readings
  and leaves the rating intact. Each account can hold up to 500 plans, 100
  templates and 2,000 outcomes per process. Further writes to a full store
  return HTTP 409. Restarting the process clears these records.
- **`/api/v1/temporal`** analyses time series per channel. Every account has its own channels (since 2026-12-01).
  Ingest and every read see only the caller's channels, so two accounts using the same name see nothing of each other.
  `/patterns`, `/rhythms`, `/optimal` and `/forecast` read the caller's first channels, and a name the caller never
  used reads as an empty channel. Rows stored before 2026-12-01 had no owner and are not read.
  - **Erasure.** Account erasure removes the stored rows and the samples not yet stored. From the moment erasure
    starts, the account's requests get a 410, and the erasure waits until any write already in progress has finished.
  - **Names.** A channel named like a body reading (`heart_rate`, `HeartRate`, `hr`, … in any capitals or
    separators) is refused with 422, because this surface is not covered by the biometric choice (since 2026-11-21).
    Personal readings do not belong there.
  - **Account bounds (since 2026-12-01).**
    - An account keeps at most 16 channels. A new one beyond that is a 409, and a batch that would bring one is
      refused whole.
    - A batch holds at most 1000 values.
    - A channel name holds at most 128 characters.
    - `/events/near` takes `window_days` from 0 to 366.
  - **Answer-size bounds (since 2026-11-24).** Every input that sets the size of an answer is bounded, and outside the
    bounds the route answers 422. Before, one request could ask for billions of points, and a negative value was a 500.
    - `/predict` takes `n_points` 1–1000 and `horizon_s` up to 30 days.
    - `/forecast` takes `days` 1–30 and returns four points a day.
    - `/correlate` takes at most 16 channels and `max_lag` 0–5000 samples; a channel keeps its newest 10000.
    - `/cycles/{channel}` takes finite frequency bounds, `min_freq` ≥ 0 and `max_freq` > 0.
    - `/templates/match/{channel}` takes a finite `threshold` from 0 to 1.
    - A JSON boolean is not a number for `n_points`, `horizon_s` or `max_lag`: it is a 422, not read as 1.
- **`/api/v5/ai-content`** assembles scripts from a written template library (`method: template_library`). The
  state labels (`stressed`, `flow`, …) are threshold rules over the values the client reports, published with
  `state_basis`, and an adaptation answer says `applied: false` because the client applies it. A script's breathing
  segment and breathing guide follow a cited pattern of the breath pacer's catalogue, with its phases, `citation` and
  `timing_source`; an intent with no cited pattern, such as `energy`, has neither.
- **`/api/v2/natural-language`** returns `matched` and a binary
  `confidence` (1.0 for a match, 0.0 otherwise). The response always
  sets `performed` to false.

Choose a catalogue with `language` in the body of `POST /process` or
`POST /suggestions`, or in the query for `GET /intents`. Use `en`
(default), `sk`, `de`, `fr` or `es`. For example, send
`{"text":"Odporuč protokol na spánok","language":"sk"}` to
`/api/v2/natural-language/process` for a Slovak reply with intent
`get_recommendation` and goal `sleep`. The first matching whole word
or phrase determines the intent. The first goal match is independent.
Matching ignores case and treats punctuation as a word boundary.
This keyword search does not interpret negation or execute commands.

Each account can hold 50 conversations. A new one beyond that limit
returns 409. Each retains the newest 100 complete request and reply pairs
in process memory. Use `DELETE /conversation/{session_id}` to free a slot.
Use a single path segment without whitespace, slashes, backslashes or
control characters. The dot segments `.` and `..` are reserved.
Blank prompts, unsupported languages and invalid session IDs return 422.
For `POST /protocol`, send the canonical goal ID, an integer duration
from 1 to 180 minutes and an optional numeric intensity from 0 to 1.

Every store here is per-account process state, bounded per account (sessions, blueprints, templates, outcomes,
scripts, conversations, and the free text and context maps they carry) and lost on restart.

**Biometric choice.** EEG band powers, heart rate, HRV, coherence and stress are biometric. In `/api/v3/ai` a
session started with `initial_biometrics`, `POST /session/update`, `POST /session/end`, `POST /predict/outcome`
with `current_biometrics` and `POST /protocol/optimize` need the explicit `PUR-BIOMETRIC` choice; in
`/api/v5/ai-content` a script generated with a `biometric_context`, `POST /adapt` and `POST /dynamic-mix` need it.
For `POST /api/v5/ai-content/session/{session_id}/complete`, omit `feedback`
to finish without sharing a report. Any nonempty feedback object requires
the same choice. A refusal leaves the session open for a retry. The response
records only whether feedback was present. The server discards the values.
Without it they answer 403 `privacy_choice_required` (reason `missing_grant`); the same requests without biometrics
do not need it. Withdrawing `PUR-BIOMETRIC` drops the caller's tuning sessions and the achievement scores computed
from biometrics (ratings and session counts stay), and the caller's scripts labelled from a biometric context with
the sessions running them (scripts labelled `unknown` stay). Until 2026-11-19 these requests used and kept the
values without checking the choice.

### Tuning sessions

Use the paths below relative to `/api/v3/ai`. A session belongs to the signed-in account.
Up to 20 sessions can be open per account in one process. A further start returns 409
until a session closes. Sessions and profiles disappear on process restart.

| Method | Path | Result |
| --- | --- | --- |
| GET | `/goals` | Catalogue keys and descriptions |
| GET | `/protocol/default/{goal}` | Starting settings for the goal |
| POST | `/session/start` | Session ID, initial settings and score |
| POST | `/session/update` | Updated settings, changes, score and adjustment count |
| GET | `/session/{session_id}/status` | Elapsed seconds and adjustment count, or inactive status |
| POST | `/session/end` | Final score, optional rating, elapsed seconds and adjustment count |
| POST | `/recommendations` | Goal defaults and summary of recent scores |
| POST | `/predict/outcome` | Current score, recent history and `predicted: null` |
| GET | `/predict/timing/{path_user_id}/{goal}` | Catalogue hours shared by all accounts |
| GET | `/profile/{path_user_id}` | Completion count, retained scores, mean rating and last completion time |
| GET | `/profile/{path_user_id}/detailed` | Per-goal means and summary of retained scores |
| POST | `/protocol/optimize` | A single adjustment without changing a session |
| GET | `/analytics/model-stats` | Operator counts for accounts, completions and retained scores by goal |

For example, start with `{"goal": "focus", "initial_protocol": {"beat_frequency": 5}}`.
Send the returned `session_id` with `current_biometrics` on each update and with
`final_biometrics` on close. A rating is optional and ranges from 1 to 5.
Known settings accept finite numbers and numeric strings. Booleans and numbers that
cannot be represented as finite floats return 400.

The score averages the goal's selected readings using field defaults for missing inputs.
Each update moves the latest settings towards the goal defaults by a fraction of
`0.3 + (1 - score / 100) * 0.5`. With a zero score, the first two updates in the example
move the beat to 13 Hz and then 14.6 Hz. These are design rules. The service does
not train a model or predict a personal outcome.

Requests with biometric readings require the explicit `PUR-BIOMETRIC` choice.
Only the latest settings and adjustment count are needed to continue tuning.
The session discards raw readings after scoring. Profiles retain up to 500 final scores
per goal and the latest 500 ratings across goals. The completion count includes older
sessions. Withdrawing the choice removes open sessions and scores, keeping ratings
and the completion count. Profile routes always report the caller's data.

## Health Analytics

**Module:** `src/fluctara/api/v1/healthanalyticscompat.py` **Prefix:** `/api/v3/health-analytics`

Metrics an account records (`hrv`, `resting_hr`, `sleep_quality`, `stress`, `focus`, `coherence`,
`blood_pressure`, `oxygen_saturation`), their trends and forecasts, a rule-based risk level, and cohorts and
interventions owned by their creator. A caller only ever reads and writes its own metrics, risk and forecasts; the
`{user_id}` path segment is ignored.

- **Direction decides the wording.** Each category carries a direction (`src/fluctara/analytics/metric_categories.py`)
  and trends use the shared rule in `src/fluctara/predictive/trends.py`: a rising stress index or resting heart rate
  is `declining`, never `improving`. The response carries both `direction` (the wording) and `metric_direction`.
- **A forecast extrapolates recorded time.** `slope_per_day` is fitted against the recording times in days, not
  against the position of a reading in the list. A forecast needs at least 3 readings spanning at least a day;
  otherwise it answers 400 and names how many readings over how many days it had. It carries `method`,
  `samples_used`, `span_days`, `forecast_from` and the per-day `predicted_values`; it has no confidence, because
  nothing here computes one.
- **A risk level is a rule, not an assessment.** `method` is `fixed_weight_rule` and `basis` states every threshold
  and weight and that they are product design values, not clinical cut-offs.
- **Platform-wide aggregates are operator-only.** `/status`, `/risk/distribution` and `/population/summary` report
  counts and the risk distribution of every account, so they require the operator role (403 otherwise), as the
  predictive population route does.

Cohort summaries and intervention effectiveness still read the metrics of whichever accounts their owner names;
closing that needs a participant-consent model and is tracked as an open finding.

## Voice Commands

**Module:** `src/fluctara/api/v1/voice.py` **Prefix:** `/api/v1/voice` · compatibility prefix `/api/v3/voice`
(`src/fluctara/api/v1/voicecompat.py`)

Commands are matched against a catalogue of regular expressions
(`src/fluctara/voice/commands.py`). Matching runs nothing: no route starts a session, changes audio or reaches a
device, so `/api/v3/voice/execute` answers `executed: false` with `reason: parsed_only_no_action_performed` and the
client performs the intent itself. `confidence` is 1.0 when a catalogue pattern matched and 0.0 when none did; the
parser scores nothing in between.

**Each account's history is its own.** A parsed command is recorded against the account that sent it, served only to
that account, cleared only by it, and carried into its personal-data export and erasure by the owner column. Earlier
versions kept one shared log: every signed-in account could read the command text of all others and delete it for
everyone. The rows that log left behind are never read again; deleting them is an owner decision, because the text in
them cannot be attributed to an account. Command text is limited to 1000 characters and a history keeps the most
recent 500 commands per account.

| Method | Path                | Description                                                             |
|--------|---------------------|---------------------------------------------------------------------------|
| POST   | `/command`          | Parse one command and record it in the caller's history                 |
| POST   | `/detect-wake`      | Whether the text starts with a wake word                                |
| GET    | `/history`          | The caller's own most recent commands (`limit` 1–200, default 50)       |
| DELETE | `/history`          | Delete the caller's own history; returns how many commands went          |
| GET    | `/intents`          | Intent catalogue                                                         |
| GET    | `/categories`       | Category catalogue                                                       |
| GET    | `/suggest`          | Example commands (POST alias for the legacy dashboard)                  |

The compatibility routes `POST /api/v3/voice/parse` and
`POST /api/v3/voice/execute` use the same parser. Read the caller's
history at `GET /api/v3/voice/history` and its size at
`GET /api/v3/voice/status`. `GET /api/v3/voice/suggestions`
lists example commands.

## Additional Domains

The following domains also expose REST endpoints. Each follows the standard engine pattern with full CRUD operations:

| Domain           | Count | Key endpoints                                                      |
|------------------|-------|--------------------------------------------------------------------|
| Expansion        | 9     | Protocol listing, session start/stop, pain/anxiety recording       |
| Global Expansion | 19    | Regional compliance, regulatory frameworks, partner certification  |
| Hub              | 9     | Partner registration, webhooks, protocol templates                 |
| i18n             | 15    | Language management, translations, accessibility (ARIA, contrast)  |
| Immersive        | 8     | Noise generation, spatial compute, journey management              |
| Mobile           | 10    | Device registration, push tokens, sync queue, HealthKit/Google Fit |
| Onboarding       | 4     | User onboarding flow, goals, contraindications                     |
| Presets          | 6     | User protocol presets (CRUD + search)                              |
| Profile I/O      | 5     | Portable profile export, stored import, delete and sections — see [Profile Export and Import](profile-io.md) |
| Protocol Gen     | 12    | Dynamic protocol synthesis and optimisation                        |
| SDK              | 21    | Third-party SDK integration, API keys, webhooks                    |
| Sync             | 7     | Session backups the caller restores alone; protocol sharing as `private`, `anonymous` or `public` (another value is 422); browse (`limit` 1–100) lists an anonymous share with `author_id` `null` (since 2026-11-24; it used to carry the author's account); one rating per account, private protocols rated only by their author |
| Voice / VoiceAI  | 13    | Voice analysis, synthesis, AI voice features; `POST /api/v1/voiceai/voice/analyze` keeps the measured voice biomarkers, so it needs the explicit `PUR-BIOMETRIC` choice (since 2026-11-21), and withdrawing the choice deletes that history |
| WebXR            | 17    | VR/AR/MR session management, spatial audio, environments           |
| WellnessAI       | 18    | Wellness recommendations, activity tracking, coaching              |

**Voice digital twins.** An active `PUR-BIOMETRIC` grant is required for these operations.
The voice panel checks permission before transmitting stress, energy or focus. The server independently
checks the signed-in account and returns HTTP 403 with `privacy_choice_required` on refusal.

- `POST /api/v1/voiceai/twin` updates the caller's levels, including optional sleep quality and coherence.
  `GET /api/v1/voiceai/twin` returns the stored state or `null`. Appending `/{path_user_id}` to either
  path preserves the authenticated owner.
- `POST /api/v3/ai-voice/digital-twin/create` stores a profile for the caller.
  `POST /api/v3/ai-voice/digital-twin/{twin_id}/recommend` uses context and updates the caller's
  recommendation history. With consent, an unknown ID starts a fresh profile in that account.
- [Withdrawing consent](user-sovereignty.md) clears the stored twin and the serving process's
  compatibility profiles. A later grant starts without the previous levels or learned recommendations.

**XR session lifetime.** `POST /api/v3/xr/session/{id}/end` preserves the
first end time and duration on retries. The operator's active session count
excludes ended sessions. After the session ends, changing spatial audio,
adding a source or recording gaze returns HTTP 409 for an authorised caller.
Start a new session to continue. Consent and ownership checks still apply.

The owner can read gaze analysis while the session remains in memory.
Withdrawing biometric consent clears its fixation totals even after
the session ends. Account erasure removes the session itself.

**WebXR session lifetime.** Under `/api/v3/webxr/session/{id}`, a repeated
`POST /start` before stopping preserves the first start time. Samples can
arrive before start. `POST /stop` freezes the sample counts and records
the stop time once. A session stopped before start has no duration.
Repeating stop returns the same result.

After stop, a new start or a sample sent to `/pose`, `/hand`, `/eye` or
`/biometrics` returns HTTP 409 for an authorised caller. Create a new
session to resume recording. The owner can read or delete a stopped
session while it remains in memory. Consent and ownership checks still apply.

**XR fixation duration.** Each fixation sent to `POST /api/v3/xr/eye-tracking/record`
may include `duration_ms` as a number or numeric string. Omit it for 200 ms.
Zero is valid. The server rejects the entire batch with HTTP 400 if a duration
is negative, nonnumeric, boolean, null or nonfinite, or if the session total
would overflow. Earlier totals remain available through
`GET /api/v3/xr/eye-tracking/{session_id}/analysis`.

**XR gaze and heart readings.** `POST /api/v3/xr/eye-tracking/record`
adds to the session's fixation count and total duration. The process
discards individual fixations after updating the totals. WebXR counts
samples at `POST /api/v3/webxr/session/{id}/eye` and `/biometrics`
without keeping their values. All three require the explicit
`PUR-BIOMETRIC` choice. Without it they return 403
`privacy_choice_required` (reason `missing_grant`). Pose and hand
samples remain available as motion data. Withdrawing `PUR-BIOMETRIC`
clears XR fixation totals while retaining the sessions. Before
2026-11-19 these routes accepted readings without checking the choice.
