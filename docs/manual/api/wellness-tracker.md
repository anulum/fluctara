# Personal Wellness Tracker — `/api/v1/health-data`

**Modules:** `src/fluctara/api/v1/health_data.py`, `src/fluctara/health_data/{observations,consent,store,report_retention}.py`

A person's own wellness record: the ratings they enter, the readings a connected source produces, the nights they slept, the meals and supplements they logged. Every route acts on the caller's own observations; nothing here reads or writes another account's.

## What every observation carries

| Field | Meaning |
|---|---|
| `provenance` | `self_report`, `device`, `connected_app` or `session` — where the value came from. A number is read differently depending on which, so it is stored with the value rather than inferred later. |
| `consent_basis` | Origin label for a typed or session value. Imports name their source consent in `consent_id`. |
| `type`, `kind`, `unit` | The observation type, whether it is a `measure`, an `interval` or an `event`, and the unit of its value. |
| `started_at`, `ended_at`, `recorded_at` | When it happened and when it reached us, ISO 8601 **with a time zone offset**; a moment without one is refused, because it cannot be placed in a day. |
| `source`, `source_record_id`, `dedupe_key` | Which source produced it and the source's own identifier, so a resynchronisation is recognised and kept once. |

Measured types are readings of metrics the product already defines — the 0–10 self-ratings of `fluctara.wellness.self_ratings`, device metrics of `fluctara.predictive.metrics`, and `resting_hr` from `fluctara.analytics.metric_categories`. The last is explicitly a resting-heart-rate reading, separate from an arbitrary `heart_rate` sample; its direction is lower-is-better. A trend over tracker data uses those shared direction rules: rising stress reads as `declining`.

## Endpoints

| Method | Path | Description |
|---|---|---|
| GET | `/types` | Every observation type with its kind, unit, bounds and direction, and the per-account limits. |
| POST | `/observations` | Record one observation the caller entered. 403 when biometric processing is unavailable. 400 names the rule it broke (bounds, a missing end for an interval, a moment without an offset, a time in the future); 409 when the account holds the most observations we keep. |
| GET | `/observations` | The caller's observations, newest first. Filters: `type` (repeatable), `since`, `until`, `limit` (≤ 500). |
| GET | `/observations/{id}` | One observation of the caller; a foreign id is the same 404 a missing one gives. |
| DELETE | `/observations/{id}` | Delete one of the caller's observations. |
| GET | `/today` | Today's observations grouped by type. **`time_zone` is required** (IANA name): the day runs from local midnight to local midnight, so an evening entry belongs to the evening's day wherever the caller is. 400 for a zone this system does not know — there is no fall back to the server's. |
| GET | `/trends/{type}` | The trend of one type over the caller's own records, including projected entries (`projected_entries` says how many): `improving`/`declining` for a type with a direction, `rising`/`falling` for a neutral one, `stable` below its significant change, `insufficient_data` below two readings. `basis` names what the answer rests on. 409 for a type that carries no value (a meal), 400 for one we do not keep. |
| POST | `/consents` | Record a consent to import from one source, naming the observation types it covers. |
| GET | `/consents` | Every consent the caller holds, granted or withdrawn, oldest first. |
| DELETE | `/consents/{id}` | Withdraw one consent. The answer states plainly that this **stops further imports and deletes nothing**, counts visible stored observations, and names the erasure route. |

The tracker checks consent before waiting to save a report and again
after it reserves the account's storage. If the owner withdraws consent
and grants it again during the wait, the earlier submission returns
`403` with reason `choice_changed`. Submit a new report under the new
grant. Renewing consent without a withdrawal leaves queued reports valid.

## Time windows

Use an ISO 8601 timestamp with Z or a numeric offset for `since` and `until`. An invalid timestamp or missing offset returns 400. Both bounds include the instant they name. For example, `02:45+02:00` occurs before `02:15+01:00` on the same date.

A manual value, interval or event (even a note alone) requires current
`PUR-BIOMETRIC` permission. The label `entered by the account holder`
identifies the source. The app checks permission before sending the entry
and the server checks again before writing. A temporary restriction hides
these reports from lists, day totals and trends. An individual lookup returns
404. The owner can still delete a stored entry by ID. Refusal or withdrawal
deletes the reports and notes, including older entries. Granting permission
again cannot restore them. Imported records retain separate source controls.

The tracker orders stored and journal observations by start instant before applying `limit`. It preserves the original offsets. Trends accept the same inclusive `since` filter. The `today` route includes local midnight and excludes the next midnight.

## Records the tracker shows but does not own

The tracker includes journal values only while `PUR-BIOMETRIC` allows
processing. Without it, lists, today’s totals and trends omit those values.
A lookup or deletion by projected ID returns 404. Withdrawing removes the
source entries and refreshes the open tracker. The tracker stores its own entries
separately and removes them on the same withdrawal.

A person who already used the mood journal does not have to enter their mood twice. Journal entries are **projected** on read: each entry appears as observations of the types it carries (mood, energy, anxiety, hours slept), timed at the entry, marked with `projected_from` naming the record that owns them and the route where they can be changed or removed. Nothing is copied into the observation store, so editing an entry in the journal changes what the tracker shows, and deleting a projected entry through `DELETE /observations/{id}` answers **409** naming `/api/v1/therapy/mood/entries` rather than pretending to delete it. A trend reports `projected_entries` so a reader knows how much of it came from elsewhere.

## Consent and erasure

Importing from a device or an application requires an active consent covering that source and that observation type; without one the import is refused. Withdrawing a consent stops further imports under it. Erasing what was already imported is the privacy pipeline's job (`/api/v1/privacy/rights/jobs`), and the withdrawal answer says so rather than implying the data is gone.

Tracker rows live in the shared store owned by the account, so the rights pipeline exports and erases them with everything else that account holds; integration tests hold that promise for both operations.

## Limits

At most 50 000 observations and 200 consent records per account, and 500 observations per response. A device that syncs every heartbeat cannot fill the store on one person's behalf.

## Connector core

`health_data/connectors/core.py` holds per-account provider credentials and an incremental cursor in a sealed GenericStore engine. An internal bind requires a published provider access route and that account's active source consent. A bounded sync runner checks that consent again, feeds each row through the existing validated/de-duplicating import method, and advances its cursor only after a page succeeds. A failed page can be replayed. Status and receipts expose no bearer or cursor token; the rights export strips these keys. Local disconnect removes local credentials but **does not revoke an OAuth grant at the provider, withdraw consent, or erase imported observations**; those are separate operations. Tests exercise this framework using a fake provider and real SQLite, not a vendor sandbox. Provider-specific workers must also serialise one account/provider sync across processes; this core does not claim a distributed lease or exactly-once concurrency.

Each connector import uses the exact consent recorded when the account
connected. The tracker checks the owner, source, scope and withdrawal
state again before saving each reading. Another active grant cannot take
over a withdrawn permission. If withdrawal interrupts a page, earlier
readings retain their original consent and the cursor stays at the last
completed page. Replaying the same reading after reconnecting preserves
its original consent identifier.

## Google Health

The server can read a Google Health account through Google's v4 API.
The old Fitbit client remains disabled. This connector has a local protocol
test, with no device measurement or production Google account qualification.

### Operator setup

Register a Google OAuth web client and an HTTPS return page. Enable Google
Health and obtain the approvals for the read permissions you use. Set
`FLUCTARA_PHI_ENCRYPTION_KEY` and keep it stable across workers. Configure
`FLUCTARA_GOOGLE_HEALTH_CLIENT_ID`, `FLUCTARA_GOOGLE_HEALTH_CLIENT_SECRET`
and `FLUCTARA_GOOGLE_HEALTH_REDIRECT_URI`. A missing OAuth setting returns
HTTP 501. Credential writes require encryption even in development.

The built-in browser page is under Settings → Integrations → Google
Health. Register the exact HTTPS URL of `/static/google-health.html`
on the same origin as the API. Configure the reverse proxy to omit the
query string from access logs for this path. The page drops the query
from browser history before exchanging the code and sends no referrer.
People who cancel the Google prompt can withdraw their local permission
on that same page.

Before authorisation, show the person which measurements you want, why
you need them, where they are kept and how to disconnect and erase them.
Use the data only for the agreed wellness feature. Follow Google's
[Health API user data and research policy](https://developers.google.com/health/policies/health-api-user-data-and-research-policy),
including its Limited Use requirements. Connecting a tracker grants no
permission for a study or clinical use.

### Link and import

Use the account's authenticated session. GET `/connection` returns the
local binding or null, without disclosing tokens or a Google identifier.
All connector paths except the tracker consent routes
start with `/api/v1/health-data/google-health`.

1. POST `/api/v1/health-data/consents` with source `google_health` and a
   nonempty scope of tracker types. Select only what you need. Supported
   types are `heart_rate`, `hrv_rmssd`, `respiratory_rate` during sleep,
   `body_mass`, `steps`, `sleep_session` and `sleep_duration`. The last two
   measure elapsed seconds and reported hours asleep respectively.
2. POST `/authorize` with the returned `consent_id`. Open `authorization_url`
   in the browser. The server stores one encrypted PKCE verifier per account.
   Starting again replaces the previous request. It expires in ten minutes.
   Every health service counts against the
   [device allowance](enterprise.md#device-allowance) of the plan; without
   room the route answers 402.
3. The registered return page must POST `state` and `code` as JSON to
   `/callback` for the same authenticated person. Remove these values from
   the page URL immediately and exclude them from logs and analytics.
   Exchanging a code consumes its state even if the exchange fails.
4. POST `/sync` and repeat while `has_more` is true. A run handles at most
   20 pages. The first window begins at the source grant. Later runs resume
   at the saved boundary. The server renews expiring tokens and checks
   Google's account identifier. The receipt counts processed readings,
   including replays. A failed page leaves its cursor available for retry.
5. DELETE `/connection` to remove local access and request revocation at
   Google. If that request fails, check permissions in the Google account.
   DELETE `/api/v1/health-data/consents/{consent_id}` stops further imports
   under that grant. These operations preserve earlier observations.
   Use `/api/v1/privacy/rights/jobs` for account erasure.

Google sends hourly heart-rate averages through rollUp. Each request
covers at most 14 days. Only complete UTC hours after permission count.
The timestamp is the beginning of the hour. A partial first hour is
excluded and the current hour waits for the next sync after it ends.
Google Health, Oura, WHOOP, Withings and Polar share a limit of 40,000 readings per account. The overall limit is 50,000, including manual and other entries.

Disconnecting removes local access first. Google receives the refresh
token for revocation. Oura, WHOOP and Withings require an access token.
If it expires within a minute or has expired, the server tries one
renewal solely to revoke access or cancel callbacks. It stores no new
credentials. If renewal fails, it tries the old token. Check the provider
account if remote cleanup fails. Always unlink Withings separately.
For Polar, Fluctara requests deregistration with the existing token.
AccessLink v3 offers no renewal.
At either limit HTTP 409 leaves the page available for retry.

The `skipped` count includes measurements outside tracker bounds,
readings you already deleted and sleep that started before permission. A deletion keeps an encrypted digest of
the source record key for your account so a later import cannot restore
the reading. Account erasure removes these digests.

### Signed notifications

Register the exact HTTPS POST path `/webhook` under the connector prefix
using [Google's subscription instructions](https://developers.google.com/health/webhooks).
Set `FLUCTARA_GOOGLE_HEALTH_WEBHOOK_SECRET` to the complete HTTP authentication
header value including its scheme. Set `FLUCTARA_GOOGLE_HEALTH_SUBSCRIPTION`
to the comma-separated list of exact subscription names, one for each
configured type. The authorised verification challenge returns 200.
A signed batch returns 204 after the server checks the original bytes
against Google's rotating public keys and records matching change signals.

If the identity lookup fails after token renewal, sync again. The server
keeps the rotated pair encrypted and checks identity before any reading.
A different identity removes the local connection and leaves past
readings untouched.

Only the next authenticated sync reads measurements. It rechecks the grant
and finishes the current scan before handling new notices. A replay
starts one day before the earliest pending change to cover local dates.
It stays within the grant and never jumps past the last completed scan.
The inbox remembers the last 128 distinct notices for a connection.
An older redelivery can trigger another scan. UPSERT and DELETE request
a scan. Neither notice directly changes or erases tracker history.

A late watch upload can change an hourly heart-rate mean, a weight
reading or the start and end of a sleep session. Under the original
active permission, the tracker updates the value and measurement times
of the same source record together, even if only the times changed.
For hours slept, it updates the start time and uses Google's reported
minutes asleep, which can differ from time in bed. The observation ID,
original recording time and consent stay the same. An unchanged record
causes no write. Missing records stay in the tracker and locally deleted
readings stay deleted.
For wire examples see
[Google's notification format](https://developers.google.com/health/notifications).

### Protocol check

Run `python -m pytest tests/unit/test_google_*.py tests/integration/test_google_*.py`
against an isolated test database. The local HTTP fixture exchanges a code,
rotates credentials, checks the provider identity and imports a synthetic
hourly average. A signed notice triggers one replay. Verify that a deleted
observation stays deleted, a withdrawn consent blocks refresh, and disconnect
removes credentials even if upstream revocation fails.

Run `python -m fluctara.devices.bench.google_health --replay` for a
synthetic three-hour comparison. Expect a mean of 70 bpm and
a difference of 1 bpm from the synthetic reference. Qualification stays
at `none`.

For an authorised comparison with a device, use an existing Google
connection with a single active heart-rate grant. Use a reference mean
for a full UTC hour, ending on the hour. Let the device upload
its data. Set `FLUCTARA_BENCH_ORIGIN` to the trusted HTTPS server origin,
`FLUCTARA_BENCH_SESSION` to a short-lived account access token and
`FLUCTARA_BENCH_REFERENCE_BPM` to that mean in whole bpm in a private process
environment. Keep credentials out of shell history. Within 24 hours,
run `python -m fluctara.devices.bench.google_health --live --owner-authorized --hour-ending TIME`
with that end time. Discard the session token afterwards. The command
synchronises the account, then compares the mean over that hour.
An incomplete sync, missing readings or ambiguous permissions stop the
comparison. A cloud account may combine devices. The result cannot
establish the accuracy of any particular sensor.

## Oura

In Settings → Integrations → Oura, select readings and grant permission.
Finish the Oura prompt, let the ring upload to the Oura app, then choose
Sync readings. This imports saved data for your wellness tracker.
It grants no research or clinical permission.

### What gets imported

Heart rate uses individual samples in beats per minute. Steps use the
daily total at the activity document timestamp. The tracker excludes a partial
first day using the activity date and the timestamp's local offset. Sleep sessions cover bedtime start
to end in seconds. Hours asleep use total sleep duration. Breathing rate
uses average breaths per minute during sleep. Sessions starting before
permission are excluded. The connector omits average HRV because the
schema does not identify the statistic and unit required for RMSSD.

Oura groups activity and sleep under the `daily` permission. Heart rate
requires `heartrate`. Linking also needs `personal` to retrieve the
account identifier. The connector discards the rest of that response.
Declining required permissions can prevent linking or importing.
The tracker only writes selected types. One Oura identity can be linked
to one account at a time.

### Operator setup

Register an Oura application and its exact same-origin HTTPS callback
at `/static/oura.html`. Keep query strings out of access logs on the
callback and webhook paths. Keep `FLUCTARA_PHI_ENCRYPTION_KEY` stable
across workers. Set `FLUCTARA_OURA_CLIENT_ID`, `FLUCTARA_OURA_CLIENT_SECRET`
and `FLUCTARA_OURA_REDIRECT_URI` privately. Missing configuration returns
HTTP 501. Also set `FLUCTARA_OURA_VERIFICATION_TOKEN` for webhooks.
Use a separate random value for that token.

The API prefix is `/api/v1/health-data/oura`. Create a tracker consent
with source `oura` and one or more of `heart_rate`, `steps`, `sleep_session`,
`sleep_duration` and `respiratory_rate`. All account calls require login.

1. POST `/authorize` with `consent_id` and open the returned
   `authorization_url`. The one-use state expires in ten minutes.
2. POST `/callback` with `state` and `code`. The server verifies PKCE,
   binds the account and seals its credentials. GET `/connection`
   returns connection status or null.
3. POST `/sync` to read up to 20 pages. Repeat while `has_more` is true.
   The server rotates expiring credentials and verifies the Oura identity.
   If the refresh request itself fails after Oura consumes the token,
   disconnect and link again. If only the identity lookup fails, sync
   again. No readings are fetched until the renewed identity matches.
   A completed scan overlaps the last day on the next
   sync to catch late uploads. Duplicate readings count as processed.
   The same source record can revise its value and measurement times under
   the original permission. Oura, Google Health, WHOOP, Withings and Polar share a limit of
   40,000 readings within the 50,000 entries per account.
4. DELETE `/connection` to remove local access and request revocation
   at Oura. The implementation uses GET for Oura's documented revocation
   URL. Verify revocation in Oura if the provider call fails. Withdrawing
   tracker consent stops imports. Neither action erases prior readings.
   Local deletions suppress reimport. Account erasure removes the stored
   records, suppression digests, credentials and notification state.

### Change notifications

Use the public HTTPS address of `/api/v1/health-data/oura/webhook` as
the callback. GET answers Oura's verification challenge. POST checks
the signature on the original bytes and a five-minute delivery window.
Notifications request a rescan from consent because the event time
can differ from the measurement time. They never directly modify history.
The next authenticated sync finishes any current scan before replaying.
Heart rate has no subscription in the current schema. Sync after upload.

Run `python -m fluctara.health_data.connectors.oura_notifications list`
with the operator settings. In place of `list`, use
`create CALLBACK_URL sleep update` to subscribe. Register each desired
combination of `sleep` or `daily_activity` with `create`, `update`
or `delete`. Use `renew ID` before the reported expiry or `delete ID`
to stop a subscription. Subscriptions belong to the application.

### Protocol check

Run `python -m fluctara.devices.bench.oura --replay` for a local
comparison using synthetic data. For a separately authorised account
use the same three private bench settings as Google Health and run
`python -m fluctara.devices.bench.oura --live --owner-authorized --hour-ending TIME`.
Use a complete UTC hour within the past 24 hours. The result weights
each distinct sample equally. It cannot establish continuous coverage
or qualify a ring. Live OAuth and hardware still require operator testing.

See [Oura authentication](https://cloud.ouraring.com/docs/authentication) and the [Oura V2 API](https://cloud.ouraring.com/v2/docs).

## WHOOP

In Settings → Integrations → WHOOP, choose readings and grant permission.
Sign in with WHOOP and return to the same browser session. Use **Sync readings**
after your band has uploaded to WHOOP. This imports saved records. It cannot
drive live feedback. A WHOOP account can link to only one local account.

The connector requests `offline` for renewal and `read:profile` to check the
account ID. Each selected group adds its corresponding permission.

- `read:sleep` supplies session length in seconds, time asleep in hours
  and respiratory rate in breaths per minute. Time asleep sums light,
  slow-wave and REM stages. It excludes wake time.
- `read:workout` supplies workout intervals in seconds.
- `read:recovery` supplies resting heart rate in beats per minute and
  RMSSD in milliseconds. These use the recovery record creation time.
  Neither is an instantaneous sample. Sleep performance is a percentage
  of sleep need met and is excluded from the tracker score.

Register a WHOOP application and set `FLUCTARA_WHOOP_CLIENT_ID`,
`FLUCTARA_WHOOP_CLIENT_SECRET` and `FLUCTARA_WHOOP_REDIRECT_URI` on the
server. Register the exact HTTPS return URL ending in `/static/whoop.html`.
Enable encrypted storage with `FLUCTARA_PHI_ENCRYPTION_KEY`. Missing
configuration returns HTTP 501. Keep secrets and callback queries out of logs.

Under `/api/v1/health-data/whoop`, POST `/authorize` with the original
`consent_id` and POST `/callback` with the returned `code` and `state`.
The eight-character state belongs to this account and expires after ten
minutes or one use. GET `/connection` returns link status. Repeat POST
`/sync` while `has_more` is true. Each scan starts no earlier than consent,
uses windows up to 14 days and checks the owner on every row. Completed
scans overlap by a day. A failed refresh request may require reconnecting.
If only the identity check fails, sync again to retry it with the saved
credentials. A different identity removes the local connection.

Optionally configure the public HTTPS URL ending in
`/api/v1/health-data/whoop/webhook` in the WHOOP developer dashboard.
POST verifies the signature over the millisecond timestamp and raw body
within five minutes. Signed sleep, recovery and workout updates or deletions
queue a rescan on the next sync. Notifications carry no replacement values.
A missing remote row does not erase local history. Delete local readings
explicitly. Replays respect local deletion.

Withdrawing permission stops imports. DELETE `/connection` removes local
access and requests revocation from WHOOP. Check access in WHOOP if
revocation fails. Both actions preserve previously imported readings.

Run `python -m fluctara.devices.bench.whoop --replay` for a synthetic
comparison. For an authorised account set `FLUCTARA_BENCH_ORIGIN` to the
HTTPS origin, `FLUCTARA_BENCH_SESSION` to the session credential and
`FLUCTARA_BENCH_REFERENCE_MINUTES` to independent minutes asleep. Run
`python -m fluctara.devices.bench.whoop --live --owner-authorized --sleep-start TIME`
with the exact offset-aware start within the last 48 hours. One absolute
difference in minutes does not establish accuracy or device qualification.

See [WHOOP OAuth](https://developer.whoop.com/docs/developing/oauth/), [webhooks](https://developer.whoop.com/docs/developing/webhooks/), [API reference](https://developer.whoop.com/api/).

## Withings

Use Settings → Integrations → Withings after uploading readings to
Withings. Select the readings to import, give permission and sign in
with Withings. Return to the same browser session. **Sync readings**
imports saved records from the start of permission. This connection
does not stream live signals.

- `user.metrics` allows device measurements. The tracker converts the
  reported scale exponent to kilograms for body mass and beats per
  minute for heart rate. It excludes objectives and ambiguous readings.
- `user.activity` allows completed daily steps and sleep summaries.
  Steps cover whole days in the reported time zone. A sleep session
  measures elapsed seconds. Time asleep uses reported sleep seconds
  converted to hours. Sleep score and average breaths per minute are
  separate choices. Only selected readings enter the tracker.

Register a public API application. Configure `FLUCTARA_WITHINGS_CLIENT_ID`,
`FLUCTARA_WITHINGS_CLIENT_SECRET` and `FLUCTARA_WITHINGS_REDIRECT_URI`.
Use an exact HTTPS return URL ending in `/static/withings.html` on a
public domain. Enable encrypted storage with `FLUCTARA_PHI_ENCRYPTION_KEY`.
Missing settings return HTTP 501. Use the same origin for notifications
and the browser return. Exclude query strings, form bodies and credentials
from proxy, access and tracing logs before enabling callbacks.

Under `/api/v1/health-data/withings`, POST `/authorize` with the original
`consent_id`. POST `/callback` with the returned `code` and one-use
`state` within ten minutes. The server sends comma-separated permissions,
binds the returned user ID to one local account and checks it again on
token renewal. GET `/connection` shows link status. Repeat POST `/sync`
while `has_more` is true. Scans use three-day windows and overlap by two
days on the next completed scan. Replays respect local deletions.

Allow HEAD and POST to `/api/v1/health-data/withings/webhook`. HEAD
answers the availability check. During linking the server subscribes
only to selected categories, 1 for weight, 4 for heart rate, 16 for
activity and 44 for sleep. Withings sends form data to a callback URL
with a secret unique to that connection. This verifies possession of
the URL. It does not sign the body. Notifications only schedule a
consent-bound read from Withings on the next sync. Restrict ingress
to the current Withings notification sources at the reverse proxy.

Withdrawing permission stops imports. DELETE `/connection` removes local
credentials and attempts to cancel subscriptions for that connection.
To revoke the app's access, unlink it in Withings too. Do this even if
subscription removal fails. Earlier readings stay in the tracker until
you remove them or erase your account.

Run `python -m fluctara.devices.bench.withings --replay` for a synthetic
scale comparison. For an authorised account set `FLUCTARA_BENCH_ORIGIN`
to the HTTPS origin, `FLUCTARA_BENCH_SESSION` to the session credential
and `FLUCTARA_BENCH_REFERENCE_KG` to an independent reference in kilograms.
Run `python -m fluctara.devices.bench.withings --live --owner-authorized --measured-at TIME`
with the exact offset-aware measurement time within the last 48 hours.
One absolute difference in kilograms cannot establish device accuracy.

See [Withings API](https://developer.withings.com/api-reference/), [notifications](https://developer.withings.com/developer-guide/v3/data-api/notifications/notification-overview/), [unlinking a partner app](https://support.withings.com/hc/en-us/articles/50079004286609-Partner-Apps-Function-Connecting-Your-Accounts).

## Polar AccessLink v3

Open **Settings → Integrations → Polar** in the built-in web app.
Choose the readings to import and sign in to Polar Flow. Return to the same
browser session. After uploading data to Flow, choose **Sync readings**.
AccessLink imports saved account records. It cannot drive live feedback or
identify a particular H10 or Verity Sense as the source.

Polar grants a single broad permission, `accesslink.read_all`. The provider
can return other fields in the same response. Fluctara requests the relevant
collections and imports only the types in the original tracker consent.

- `sleep_session` records the full sleep interval in seconds.
  `sleep_duration` records hours asleep after subtracting interruptions.
  `sleep_score` uses Polar's score from 1 to 100. The connector skips
  duration or score if the corresponding input is missing. Polar lists
  up to 28 days of sleep. Both timestamps must include UTC offsets.
- `activity_session` records exercise intervals in seconds. Polar lists
  exercises uploaded to Flow in the past 30 days and only after the
  client registered the user.
  The connector skips exercises without `start_time_utc_offset` and
  applies that offset in minutes to the local start. It imports neither
  steps nor individual heart rate samples.

An interval must start on or after consent and finish before the scan
begins. Intervals must be positive and at most 24 hours long. Each collection
must fit within 2 MiB, 500 records and 500 potential readings. A new scan
reads the available lists again to pick up late uploads and corrections.

### Operator setup and account API

Register a Polar AccessLink v3 client. Set `FLUCTARA_POLAR_CLIENT_ID`,
`FLUCTARA_POLAR_CLIENT_SECRET` and `FLUCTARA_POLAR_REDIRECT_URI` on the
server. Register the exact HTTPS return URL ending in `/static/polar.html`.
Set `FLUCTARA_PHI_ENCRYPTION_KEY` for encrypted storage. Missing settings
return HTTP 501. Keep credentials and callback queries out of logs.

1. POST `/api/v1/health-data/consents` with `source` set to `polar`
   and a non-empty `scope` array of the tracker types above.
2. Under `/api/v1/health-data/polar`, POST `/authorize` with `consent_id`.
   After the browser returns, POST `/callback` with `code` and `state`.
   State belongs to this account and expires after ten minutes or one use.
   Fluctara exchanges the code and registers a random member ID with Polar.
   Both the Polar user ID and the member ID must match. If Polar returns
   HTTP 409 for an existing registration, Fluctara refuses the link with
   HTTP 502. It never takes over that registration.
3. GET `/connection` to check the link. Repeat POST `/sync` while
   `has_more` is true. AccessLink v3 supplies no refresh token. After
   the reported expiry, disconnect and link again. Resolve any remaining
   registration in Polar before retrying.
4. DELETE `/connection` removes local access and pending notices first,
   then requests deregistration at Polar. If this fails, check access in
   Polar. DELETE `/api/v1/health-data/consents/{id}` stops further imports.
   Both actions preserve earlier readings. Use DELETE
   `/api/v1/health-data/observations/{id}` to delete one reading. An
   encrypted source digest prevents its return until account erasure.

### Signed Polar notifications

Polar allows one webhook per client. Expose HTTPS POST at
`/api/v1/health-data/polar/webhook` and preserve the request bytes.
With the client credentials and encrypted storage configured, leave
`FLUCTARA_POLAR_WEBHOOK_SECRET` unset only during initial registration.
Polar sends a `PING` before returning the key. This setup probe must
carry the event and signature headers but cannot queue an import.

Use `python -m fluctara.health_data.connectors.polar_notifications list`
to check for an existing registration. For a new one, run
`python -m fluctara.health_data.connectors.polar_notifications create CALLBACK_URL KEY_FILE`
with the full HTTPS webhook URL and a new private file outside the repository.
The command subscribes to `SLEEP` and `EXERCISE` by default. Polar supplies
the signing key only once. Immediately load the file contents into
`FLUCTARA_POLAR_WEBHOOK_SECRET` on every receiver. Keep this key separate
from the client secret. The same command accepts `activate`, `deactivate`
and `delete ID` to manage the registration.

Forward `Polar-Webhook-Event` and `Polar-Webhook-Signature` unchanged.
After setup, the receiver verifies HMAC-SHA256 over the exact body,
including subsequent probes. It rejects bodies over 16 KiB. A verified notice for a linked
account and selected collection requests a fresh scan on the next sync.
The receiver never follows a URL from the notice.

### Sleep comparison

Run `python -m fluctara.devices.bench.polar --replay` for a synthetic
comparison. The eight-hour example includes one hour awake, giving
420 minutes asleep and a five-minute difference from the reference.

For an owner-authorised comparison, grant `sleep_duration` before sleep.
Set `FLUCTARA_BENCH_ORIGIN` to the HTTPS origin, `FLUCTARA_BENCH_SESSION`
to the account session credential and `FLUCTARA_BENCH_REFERENCE_MINUTES`
to independent minutes asleep. Run
`python -m fluctara.devices.bench.polar --live --owner-authorized --sleep-start TIME`
with the exact ISO 8601 start and offset within the last 48 hours.
This syncs the account and compares one matching reading. An absolute
difference in minutes cannot establish sleep accuracy or qualify hardware.

See [Polar AccessLink API](https://www.polar.com/accesslink-api/).
