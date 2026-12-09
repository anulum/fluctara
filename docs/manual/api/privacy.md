# Privacy & Notifications

This page covers the privacy-rights API and the notification delivery system. The controls described here support privacy operations; they are not, by themselves, a certification of legal compliance.

## Privacy & Consent Management

**Module:** `src/fluctara/api/v1/privacy.py` **Prefix:** `/api/v1/privacy`

The privacy API is owner-scoped by the authenticated user. A versioned registry declares purposes, authority modes, recipients, allowed processing actions, retention profiles, and the complete cross-store component manifest. A durable CTX-RIGHTS coordinator executes access, portability, erasure, withdrawal, restriction, objection, and allowlisted rectification jobs across biometric-forgetter, compatibility-memory, application, auth, mail, billing, generic, device, telemetry, rights-authority, and backup surfaces. The biometric component (`CMP-BIOMETRIC`, component manifest `2026-11-24.1`) runs first and only on erasure: it calls every forgetter in `BIOMETRIC_FORGETTERS`, so readings kept in process memory (compatibility sessions, streaming buffers, socket scorers) leave with the account rather than at the next restart; what a forgetter writes, such as a passport revision without its measured anchors, is then erased with the account's other rows. Immediately after `CMP-BIOMETRIC`, the compatibility-memory component (`CMP-COMPAT-MEMORY`, component manifest `2026-11-24.2`) runs on erasure only: it invokes every declared eraser in `fluctara.privacy.compat_memory_erasure.COMPAT_MEMORY_ERASERS` for registered routers and services loaded in the serving process, including the route and process-wide Advanced AI suites, clearing non-biometric per-account process-memory records (favourites, playlists, play history, ratings, community profiles and social links, cloud and sync backups, collaboration messages and presence, AI chat and birth dates, push tokens, preferences, and owned compat records) in the serving process without importing dormant routers. The registry also covers notifications, coaching and lesson progress, optimiser caches, cognitive scores, breathing, entrainment and immersive sessions, and visualiser state. Rooms, channels, and sessions hosted by the erased account in compatibility stores are erased whole (matching `CMP-GENERIC`), while references left on other accounts' items are removed and derived aggregates recomputed. Because process memory is local to the serving worker process, clearing it does not affect separate worker processes. The auxiliary component (`CMP-AUXILIARY`) also exports and erases the subject's session outcomes in `outcomes.db` (protocol, duration, time; its readings were already reset by `CMP-BIOMETRIC`) and their ARSIS profile in `arsis_profiles.db` (since component manifest `2026-11-24.3`; before, account erasure reached neither file and neither was in the export). A job is `partial` only when some component did its part; failures beside components the operation does not apply to make it `failed`.

| Method       | Path                                              | Request Model                 | Description                                                                                                                                                                                                 |
|--------------|---------------------------------------------------|-------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| GET          | `/registry`                                       | ---                           | Return the machine-readable purpose, retention, and component registry.                                                                                                                                     |
| GET          | `/privacy-copy`                                   | ---                           | Return user-facing copy generated from the same versioned registry.                                                                                                                                         |
| POST         | `/consent`                                        | `ConsentRequest`              | Append the authenticated user's explicit grant or decline. Stale notice versions and unknown purposes are rejected.                                                                                         |
| GET          | `/consent`                                        | ---                           | Return the authenticated user's latest decision for each purpose.                                                                                                                                           |
| POST         | `/consent/withdraw/{purpose}`                     | ---                           | Append a withdrawal without deleting the earlier evidence record. Withdrawing `PUR-BIOMETRIC` also removes the calibration passport's measured anchors. |
| POST         | `/restrictions`                                   | `RestrictionRequest`          | Activate or release an owner-scoped restriction or objection for one purpose or `*`.                                                                                                                        |
| POST         | `/processing/check`                               | `ProcessingCheckRequest`      | Evaluate purpose, notice, action, grant, retention, and restriction state before a server processing action.                                                                                                |
| POST         | `/rights/jobs`                                    | `RightsJobRequest`            | Create or replay an idempotent access, portability, or erasure job. Purpose-specific and operator operations are rejected in favour of dedicated or future reviewed workflows.                              |
| GET/POST/GET | `/rights/jobs/{job_id}`, `.../run`, `.../receipt` | ---                           | Inspect, execute, or retrieve the value-free receipt for an owned job. Another user receives 404 rather than cross-account state.                                                                           |
| GET          | `/export`                                         | ---                           | Execute an access export. Replays rehydrate current artifacts only when their SHA-256 digests match the originally completed job.                                                                           |
| DELETE       | `/data?idempotency_key=...`                       | ---                           | Execute cross-store erasure. A controlled idempotency key is mandatory. Backup copies receive a tombstone for restore-time reconciliation.                                                                  |
| PATCH        | `/rectification/profile`                          | `ProfileRectificationRequest` | Change only allowlisted profile fields and retain field names plus before/after digests, never the corrected values, as evidence.                                                                           |
| POST         | `/anonymize`                                      | `AnonymizeRequest`            | Anonymize a data record at a specified level. Supports `pseudonymized` (replace identifiers with tokens) and `anonymized` (irreversible removal of all identifiers).                                        |
| GET          | `/audit`                                          | ---                           | Retrieve the authenticated user's legacy privacy audit log. Lists privacy-relevant operations (consent changes, exports, deletions, access events). Accepts optional `limit` query parameter (default 100). |

### Privacy Request Models

**ConsentRequest:**

``` json
{
  "purpose": "biometric_processing",
  "granted": true,
  "notice_version": "2026-07-30.1"
}
```

Clients must obtain purpose identifiers and the current notice version from `/registry`. Idempotency keys are opaque identifiers of 1--128 characters using letters, digits, `.`, `_`, `:`, or `-`; do not place names, email addresses, tokens, or health data in them.

### Receipts and Exceptional States

Receipts contain component status, controlled reason codes, schema/registry versions, timestamps, and digests. They deliberately exclude personal values. An access or portability replay returns HTTP 409 if a component can no longer reproduce the original artifact digest.

A reviewed legal hold may retain an affected live component and records the hold code and next review time in the receipt. Backups do not use legal holds: erasure records a subject tombstone, and every restore must reconcile those tombstones before restored data is made available. Device erasure removes local credentials and cached state; it may return `delayed` with `device.local_purge_provider_reconciliation_required` until a verified upstream provider-revocation contract exists. A local receipt must not be read as proof of provider-side deletion.

### Billing, Listening and Render Records

The billing component `CMP-BILLING` (component manifest `2026-09-15.2`) reads the billing database on a read-only connection. In write-ahead-log mode all reads share one snapshot; a rollback-journal database, which the render stores create before the billing store has opened it, is read statement by statement so an export never holds render admissions or webhook writes waiting. Access and portability return:

- checkout sessions, subscriptions, invoices and the latest provider subscription state for the account;
- grants recorded for the account email;
- provider webhook events whose payload names the account ID, the account email, or a checkout session, subscription, invoice, provider subscription, provider customer or provider event identifier from the account's own billing rows. Values the client chooses, such as listening or render intents, never select events, so they cannot match another customer's event;
- listening start admissions;
- the render capacity window and every render operation, without the worker settlement token;
- the stored request of each render that has not started, the recorded reason of each failed render, and the receipt of each retained render result: media type, SHA-256, size, chunk count and attachment headers.

The export does not copy retained audio. The owner recovers it with `GET /api/v1/audio/operations/{operation_id}/result`. Requests, failure reasons and receipts are decrypted through the validators used for delivery; they are never exported as absent. Without the encryption key the component fails as retryable (`billing.custody_key_unset`); changed or corrupt custody fails without retry (`billing.custody_unreadable`) and waits for operator review. Webhook events and render custody are read in pages that finish before any row is processed.

Credentials, key material and values that work as credentials are removed from rows and from keys nested in stored JSON in every component: fields named `*_token`, `*_secret` or `*_sealed`, API keys (`api_key`), password and token hashes, lookup hashes, recovery codes, passkey public keys and challenges, provider checkout URLs (they embed the checkout's client secret) and rendered mail bodies (a queued or failed message still carries live verification, reset and unsubscribe links; its subject, template, status and body hash are exported). Network values recorded about the subject are exported: the IP address stored with consent evidence and audit entries, the IP address and user agent columns of mail consents, and request fingerprints. Because these names are withheld wherever they occur, a `url`, `text_body` or `html_body` key that the subject stored in their own data (for example in a generic record) is also left out of the export. The application component also exports the subject's audit entries, the same records `/audit` returns; erasure retains them.

**White-label SDK records (since component manifest `2026-11-26.1`).** The `/api/v1/sdk` suite stores its organisations, licences, clinicians, patients, usage events and widgets in the application database, each owned by the account that registered the organisation, so the generic component (`CMP-GENERIC`) exports them on access and portability and erases them on account erasure. Licence API keys are left out of the export.

A group room is stored with its host, but it holds every participant's seat. The generic component (`CMP-GENERIC`, component manifest `2026-11-23.1`) therefore also exports the subject's places in rooms other accounts host — the room's id, host and status, the subject's own seat (display name, join time, score and its sharing choice, calm, alert, check-in note and their sharing choice) and whether the subject is still listed as invited, never another participant's data — and erasure removes that seat and invitation slot while the room stays for its other members; a released average that covered the subject is dropped with it. Collective rooms are kept until their host deletes them (`RET-GROUP-SESSION`, owner decision 2026-11-23; retention registry `2026-11-23.1`); a member removes their own seat by leaving. A room the subject **hosts** is exported as the host's own view of it — another member's score, calm, alert and note only where that member shares them with the host, never their sharing choices and none of the room's internal release state — and erased whole with the subject's rows.

**Research records from collective sessions (since 2026-11-23).** An operator tool, `tools/group_research_records.py --out <new file>`, writes research records from ended group rooms; no HTTP route offers them. A participant is included only when the processing gate allows exporting their data for `PUR-RESEARCH` — an active research grant — and, while the research retention profile is not approved, the gate refuses everyone, so the file is empty until the owner decides it. Each record carries pseudonyms for the participant and the room (HMAC-SHA256 under a fresh 32-byte salt per run, never written or printed, so runs link neither to each other nor to account ids), the protocol, start and end to the minute, the member count, the participant's own calm and alert, their own score only while their `PUR-BIOMETRIC` choice allows its export, and a room band only where every participant it covers is itself in the file with that value. Never a note, a display name or a sharing choice. The start and end times and the member count remain quasi-identifiers. The file is created new and readable by its owner only.

Erasure removes no billing row. When the account has any, the component is `retained` with `billing.owner_decision_required` until the owner sets accounting and result retention. Its count equals the rows an export returns, and erasure does not need the encryption key.

**Consent proofs (`CMP-RIGHTS`, since component manifest `2026-12-09.1`).** An erasure deletes the consent records with everything else. Before any component deletes, the coordinator keeps a minimised proof of each consent decision (GDPR Art. 7(1)): the keyed account hash used for tombstones, the component, the purpose, the notice version or consent-text hash, whether consent was given, and the decision and withdrawal times. No e-mail address, IP address, user agent, region or free text is kept; a value that is not a short code is kept only as a digest. The decisions come from `rights_grants` (`CMP-RIGHTS`), `consent_records` (`CMP-ORM`), the sealed data-collection consents (`CMP-GENERIC`) and `mail_consents` (`CMP-MAIL`). `DELETE /api/v1/data/user` keeps the same proofs for the data-collection consents it deletes and reports `consent_proofs_retained`. The retention profile `RET-CONSENT-PROOF` (retention registry `2026-12-09.1`) deletes each proof three calendar years after the erasure, through the daily `fluctara ops consent-proof-retention` sweep. The `CMP-RIGHTS` receipt reads `rights.choices_erased_consent_proofs_and_request_evidence_retained`.

**Evidence stores (`CMP-INTEGRITY`, since component manifest `2026-11-24.4`).** Delivery receipts (`delivery.db`), evidence graphs (`evidence-graph.db`) and claim lifecycles (`claim-lifecycle.db`) are append-only, and each owner's revisions are HMAC-chained, so deleting one would break the verification of the rest; before this version no component reached them. Access and portability export the subject's receipts with their events, their graphs as the pseudonymous `GET /api/v1/evidence-graphs/{graph_id}/export` document (no subject mapping) and every revision of their claims, oldest first. Every exported record is verified first: a receipt whose header, event chain or signed head no longer verifies, like a graph or claim whose chain does not, fails the export (the component is `failed` with `adapter.exception`) rather than being exported or left out. Receipts have been verified this way since 2026-11-26; until then they were exported as stored. Erasure deletes none of them: the component is `retained` with `integrity.retained_under_ret-integrity` and counts one per receipt, graph and claim. The retention profile `RET-INTEGRITY` (retention registry `2026-11-24.1`) states the basis; its exact text and period await the owner's confirmation, so until it is approved the review date is `owner_decision_required`. A store that was never created is not created by a rights job.

**AnonymizeRequest:**

``` json
{
  "record": {
    "user_id": "usr_abc123",
    "name": "Alice",
    "email": "alice@example.com",
    "eeg_alpha_power": 12.5
  },
  "level": "pseudonymized"
}
```

Supported `level` values:

| Level           | Behaviour                                                                                                                            |
|-----------------|--------------------------------------------------------------------------------------------------------------------------------------|
| `pseudonymized` | Replace each identifier field with the first 12 hex digits of its HMAC-SHA256 under `FLUCTARA_PRIVACY_HMAC_KEY`. The same value under the same key gives the same token, so records stay linkable. |
| `anonymized`    | Replace each identifier field with `[REDACTED]`.                                                                                     |

The identifier fields are `email`, `display_name`, `full_name`, `birth_date`, `birth_time`, `birth_lat`, `birth_lon` and `ip_address`, and, since 2026-11-25, the device and biometric identifiers `device_id`, `device_serial`, `serial_number`, `mac_address`, `biometric_id` and `audio_samples` (a raw voice recording, from which a voice print can be made). Every other field is returned unchanged.

## Profile Field Privacy Architecture

The review-stage profile field contract is stored at `privacy/profile_field_taxonomy_v1.json` and validated by `tools/profile_privacy_architecture.py`. It is a data-minimisation and DPIA input, not a storage schema, collection instruction, legal opinion, or declaration that the dependent profile service exists.

The registry defaults to denial and covers administration, anthropometry, anatomy, auditory, visual, tactile, vestibular, thermal, physiology, rhythm, accessibility, preference, context, inferred, imported, and calibrated fields. Each allowlisted field resolves to:

- one executable purpose and grant mode;
- provenance, confidence, freshness, and optionality;
- sensitivity, retention, recipients, export, and deletion treatment;
- a field-specific purpose and minimisation rationale; and
- unresolved implementation gates.

The same object explicitly prohibits curiosity-only physique measurements, exact birth details, body scans, microphone or voice recordings, eye tracking, raw longitudinal physiology, exact location trails, opaque health or personality scores, unbounded provider imports, biometric identity templates, and diagnosis-shaped narratives.

Current ORM, request, update, and compiler-input declarations are compared with the recorded legacy inventory at validation time. Every current field has a keep, replace, split, transient, retire, or move-outside-profile disposition. Unknown free-form profile fields are not part of the allowlist.

The high-risk pre-assessment remains `DPIA_REQUIRED_BEFORE_PROFILE_SERVICE`. Sensitive, imported, calibrated, and derived processing stays blocked behind formal owner/privacy review, approved executable retention, security review, versioned notices, and provider review where applicable. Physiological summaries are session-only; raw signals must never become durable profile fields.

Run the focused contract:

``` console
python -m tools.profile_privacy_architecture validate
python -m tools.profile_privacy_architecture report
python -m tools.profile_privacy_architecture self-test
```

The report joins every field to its purpose, grant mode, retention profile, recipient allowlist, export/deletion behaviour, and residual gates. It contains no personal values.

## Notifications

**Module:** `src/fluctara/api/v1/notifications.py` **Prefix:** `/api/v1/notifications`

The notification API manages template-driven legacy in-app notifications, push/SMS-style channel metadata, rule-based alerting, escalation policies, and per-user preferences. It does not send email. Any request that explicitly asks for the legacy `email` channel is rejected with `legacy_notification_email_disabled` because real email must go through the durable, consent-aware mail outbox documented under the mail API.

### Templates

| Method | Path                       | Request Model | Description                                                                                                                              |
|--------|----------------------------|---------------|------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/templates`               | ---           | List all notification templates. Templates define the message structure, supported non-email legacy channels, and variable placeholders. |
| GET    | `/templates/{template_id}` | ---           | Retrieve a template by ID. Returns 404 if not found.                                                                                     |

### Sending & Managing Notifications

| Method | Path                         | Request Model | Description                                                                                                                                                                                                                           |
|--------|------------------------------|---------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/send`                      | `SendRequest` | Send a non-email legacy notification to a user. Renders the specified template with the provided context variables. Delivers to the specified non-email channels or the template defaults. Accepts an optional priority and category. The context is kept as the notification's metadata, so a key named like a body reading at any depth (`heart_rate`, `HRV`, a `pulse` inside a list …) needs the explicit `PUR-BIOMETRIC` choice; withdrawing the choice deletes such notifications (since 2026-11-21). The v3 compatibility routes `POST /api/v3/notifications/send`, `/send-template` and `/rules/{rule_id}/evaluate`, and `/ws/notifications` `send` and `evaluate_rules` (since 2026-11-24), follow the same rule for their metadata, variables, context and metric values; a fired alert keeps its metric values in its metadata. |
| GET    | `/{user_id}`                 | ---           | List notifications for a user. Accepts optional `limit` (1–200, default 50) and `status` (`unread`, `read`, `dismissed`) query parameters.                                                                                                   |
| GET    | `/{user_id}/unread_count`    | ---           | Return the count of unread notifications for a user.                                                                                                                                                                                  |
| GET    | `/{user_id}/stats`           | ---           | Return notification statistics for a user (total sent, read rate, average response time, by-category breakdown).                                                                                                                      |
| POST   | `/{notification_id}/read`    | ---           | Mark a notification as read. Returns 404 if not found.                                                                                                                                                                                |
| POST   | `/{notification_id}/dismiss` | ---           | Dismiss a notification (hides it from the default list). Returns 404 if not found.                                                                                                                                                    |
| POST   | `/{user_id}/read_all`        | ---           | Mark all unread notifications for a user as read. Returns the count of notifications marked.                                                                                                                                          |

### Rules & Alerting

| Method | Path               | Request Model     | Description                                                                                                                                                                        |
|--------|--------------------|-------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/rules`           | `RuleRequest`     | Create an alert rule. When the rule's conditions are satisfied during evaluation, a notification is sent using the specified template. Supports cooldown to prevent alert fatigue. |
| GET    | `/rules/{user_id}` | ---               | List all alert rules for a user.                                                                                                                                                   |
| DELETE | `/rules/{rule_id}` | ---               | Delete an alert rule. Returns 404 if not found.                                                                                                                                    |
| POST   | `/rules/evaluate`  | `EvaluateRequest` | Evaluate all rules for a user against a set of metrics. Returns an array of notifications that were fired by matching rules. A metric named like a body reading (`hrv_rmssd`, `Heart_Rate`, `hr`, … in any capitals or separators) needs the explicit `PUR-BIOMETRIC` choice, because a fired notification keeps the values; withdrawing the choice deletes those notifications (since 2026-11-21). |

### Escalation Policies

| Method | Path          | Request Model       | Description                                                                                                                                           |
|--------|---------------|---------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/escalation` | `EscalationRequest` | Create an escalation policy with ordered stages. Each stage defines a delay, channels, and recipients for progressively urgent notification delivery. |
| GET    | `/escalation` | ---                 | List all escalation policies.                                                                                                                         |

### User Preferences

| Method | Path                     | Request Model        | Description                                                                                                                             |
|--------|--------------------------|----------------------|-----------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/preferences/{user_id}` | ---                  | Retrieve notification preferences for a user (enabled channels, digest frequency, quiet hours, muted categories).                       |
| PUT    | `/preferences/{user_id}` | `PreferencesRequest` | Update notification preferences. All fields are optional; only provided fields are changed. `email` is rejected on this legacy surface. |

### Notification Request Models

**SendRequest:**

``` json
{
  "user_id": "usr_abc123",
  "template_id": "session_complete",
  "context": {
    "session_duration": 600,
    "evs_score": 0.87,
    "protocol": "gamma_40hz"
  },
  "channels": ["in_app", "push"],
  "priority": "normal",
  "category": "session"
}
```

**RuleRequest:**

``` json
{
  "name": "High HRV alert",
  "user_id": "usr_abc123",
  "conditions": [
    {"metric": "hrv_rmssd", "operator": "gt", "threshold": 120.0}
  ],
  "template_id": "biometric_alert",
  "channels": ["push"],
  "priority": "high",
  "cooldown_seconds": 300
}
```

Each condition object contains:

| Field       | Description                                                                           |
|-------------|---------------------------------------------------------------------------------------|
| `metric`    | The metric name to evaluate (must match a key in the `EvaluateRequest.metrics` dict). |
| `operator`  | Comparison operator: `gt`, `lt`, `gte`, `lte`, `eq`.                                  |
| `threshold` | Numeric threshold for the comparison.                                                 |

**EvaluateRequest:**

``` json
{
  "user_id": "usr_abc123",
  "metrics": {
    "hrv_rmssd": 135.2,
    "alpha_power": 14.8,
    "session_count_today": 3
  }
}
```

**EscalationRequest:**

``` json
{
  "name": "Critical biometric deviation",
  "stages": [
    {
      "delay_seconds": 0,
      "channels": ["push"],
      "recipients": ["user"]
    },
    {
      "delay_seconds": 300,
      "channels": ["sms"],
      "recipients": ["user", "provider"]
    }
  ]
}
```

**PreferencesRequest:**

``` json
{
  "enabled_channels": ["in_app", "push"],
  "digest_frequency": "daily",
  "quiet_hours_start": 22,
  "quiet_hours_end": 7,
  "muted_categories": ["marketing"]
}
```

All fields are optional. `quiet_hours_start` and `quiet_hours_end` are integers representing hours in 24-hour format. Supported `digest_frequency` values: `realtime`, `hourly`, `daily`, `weekly`.

`email` is intentionally not a supported legacy notification channel. Use `/api/v1/mail/preferences` and the durable mail outbox for transactional, security, billing, product-notice, digest, research, or marketing email.
