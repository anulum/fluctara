<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Database Architecture
-->

# Database Layer

Fluctara uses SQLAlchemy 2.0 ORM with Alembic migrations. All models are defined in `src/fluctara/db/models.py`. The database is optional — when not configured, engines operate in-memory only.

## Models

### User & Profile

| Model     | Fields                                                                                                                                                    |
|-----------|-----------------------------------------------------------------------------------------------------------------------------------------------------------|
| `User`    | `id` (UUID), `email`, `display_name`, `password_hash`, `is_active`, `created_at`                                                                          |
| `Profile` | `id` (UUID), `user_id` (FK), `birth_date`, `birth_time`, `birth_lat`, `birth_lon`, `iaf` (Individual Alpha Frequency), `chronotype`, `preferences` (JSON) |
| `Preset`  | `id` (UUID), `user_id` (FK), `name`, `carrier_hz`, `beat_hz`, `noise_type`, `noise_amp`, `params` (JSON)                                                  |

### Session & Biometrics

| Model             | Fields                                                                                                                                                                |
|-------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `EntSession`      | `id` (UUID), `user_id` (FK), `protocol_type`, `duration_s`, `evs_grade` (A–F), `evs_avg`, `state_json`, `started_at`, `ended_at`                                      |
| `BiometricRecord` | `id` (UUID), `session_id` (FK), `timestamp`, `hr` (bpm), `hrv_rmssd` (ms), `eeg_delta`, `eeg_theta`, `eeg_alpha`, `eeg_beta`, `eeg_gamma`, `evs_score`, `device_type` |
| `GroupSession`    | `id` (UUID), `host_id`, `title`, `max_participants`, `status`, `started_at`, `ended_at`                                                                               |

### Clinical

| Model             | Fields                                                                                                    |
|-------------------|-----------------------------------------------------------------------------------------------------------|
| `ClinicalOutcome` | `id` (UUID), `user_id` (FK), `instrument` (PHQ-9, GAD-7, ISI), `score`, `severity`, `recorded_at`         |
| `ResearchStudy`   | `id` (UUID), `title`, `pi` (principal investigator), `irb_number`, `phase`, `config` (JSON), `created_at` |

### Privacy & Admin

| Model           | Fields                                                                                                 |
|-----------------|--------------------------------------------------------------------------------------------------------|
| `ConsentRecord` | `id` (UUID), `user_id` (FK), `purpose`, `granted`, `granted_at`, `withdrawn_at`                        |
| `AuditEntry`    | `id` (UUID), `user_id`, `action`, `resource`, `details` (JSON), `ip_address`, `timestamp`              |
| `Notification`  | `id` (UUID), `user_id` (FK), `channel` (in_app, email, push), `title`, `body`, `is_read`, `created_at` |

### Multi-Tenant

| Model          | Fields                                                                             |
|----------------|------------------------------------------------------------------------------------|
| `Tenant`       | `id` (UUID), `slug`, `name`, `plan`, `branding` (JSON), `is_active`, `created_at`  |
| `TenantMember` | `id` (UUID), `tenant_id` (FK), `user_id` (FK), `role` (member, admin), `joined_at` |

### Analytics & Reporting

| Model            | Fields                                                                                                    |
|------------------|-----------------------------------------------------------------------------------------------------------|
| `AnalyticsEvent` | `id` (UUID), `user_id`, `event_type`, `value`, `metadata` (JSON), `timestamp`                             |
| `Report`         | `id` (UUID), `user_id`, `report_type`, `title`, `content` (JSON), `format` (json, csv, pdf), `created_at` |

## GenericStore — Flexible Entity Storage

The `GenericStore` table is the backbone of the ORM engines. It provides engine-agnostic key-value storage with JSON payloads:

| Column        | Type               | Description                                                  |
|---------------|--------------------|--------------------------------------------------------------|
| `id`          | Integer            | Auto-incremented primary key                                 |
| `engine`      | String             | Engine name (e.g., `"community"`, `"gamification"`)          |
| `entity_type` | String             | Entity category (e.g., `"profile"`, `"challenge"`)           |
| `entity_id`   | String             | Unique identifier within the (engine, entity_type) namespace |
| `user_id`     | String (nullable)  | Optional user association for filtered queries               |
| `data_json`   | Text               | JSON-serialised entity payload                               |
| `version`     | Integer            | Optimistic compare-and-set revision (starts at `1`)          |
| `created_at`  | DateTime (UTC)     | Creation timestamp                                           |
| `updated_at`  | DateTime (UTC)     | Last modification timestamp                                  |

### Indices

- `(engine, entity_type, entity_id)` — unique lookup, and the target of the upsert
- `(engine, entity_type)` — listing within an engine
- `(user_id)` — owner-scoped reads

This design trades query flexibility for schema simplicity: any engine can persist arbitrary JSON documents without requiring table migrations. The `PersistentEngineMixin` (`src/fluctara/db/persistent.py`) provides the CRUD interface that all ORM engines inherit.

**Multi-process concurrency control.** Alembic revision `e2f3a4b5c6d7` adds the non-null `version` column to `generic_store` (backfilling existing rows to `1`). Database-backed `PersistentEngineMixin._mutate` and `_store_if_absent` coordinate across independent worker processes with optimistic compare-and-set updates (`WHERE id = :id AND version = :expected`, incrementing `version` on every write) and atomic `INSERT ... ON CONFLICT DO NOTHING` on first creation, pairing SQLite writes with `BEGIN IMMEDIATE` so deferred read-to-write upgrades cannot deadlock. Contended mutations reload fresh committed state and retry within a bounded `max_retries` limit before raising `ConcurrentMutationError`. File-backed `UserStore` connections (`src/fluctara/platform/store.py`) enable SQLite WAL mode, `PRAGMA busy_timeout = 5000`, and `PRAGMA foreign_keys = ON`.

After eight unsuccessful attempts, SQLite version conflicts add up to 50 ms of backoff based on the time spent in the last attempt. The worker rolls back before waiting and reads a fresh version on retry. A busy SQLite `BEGIN IMMEDIATE` on an existing row can use one retry from the same 32-attempt default. A second busy acquisition propagates the database error. Mutation callbacks must remain safe to repeat. The engine does not retry a failed write or commit.

For a direct `_store` upsert, a clean session can retry `BEGIN IMMEDIATE` once on `SQLITE_BUSY`. The session rolls back the failed reservation before waiting. Each attempt can use the configured SQLite busy timeout. A second refusal reaches the caller. Pending changes stay under the caller's control. The retry never repeats an insert, update or commit.

**Sealing at rest.** A store that holds protected health information sets `_seal_at_rest`, and its `data_json` is then sealed with AES-GCM under `FLUCTARA_PHI_ENCRYPTION_KEY` (a `phi1:` prefix; `src/fluctara/db/field_seal.py`). In production such a store refuses to write unsealed. Therapy sessions and fNIRS devices and recordings seal since 2026-11-25, like the other parts of their engines. Every class that shares an engine name declares the same policy, because a class that does not seal cannot read a sealed row; `fluctara.db.phi_reseal.sealed_engine_names` refuses a mixed engine. Rows stored before a store sealed, or while no key was set, stay readable and are sealed by [`fluctara ops phi-reseal`](../userguide/cli.md#ops-phi-reseal).

## Dedicated Billing Store

Billing state is isolated from the main application database through `FLUCTARA_BILLING_DB_PATH` and `src/fluctara/billing/sqlite_store.py`. The store creates its own schema-version row and persists:

- checkout sessions
- subscription records
- invoice metadata
- granted-access entitlements
- provider webhook event ledger rows

This separation keeps auth and billing records out of deploy/code paths when production points `FLUCTARA_BILLING_DB_PATH` at `/var/lib/fluctara/billing.db` or an equivalent protected data directory. Provider webhooks are recorded idempotently by provider, event type, and provider event ID when present. Local granted-access configuration is seeded into the billing database at startup so existing grants remain auditable even if the original environment allowlist is later removed.

## Normalised One-Time Commerce

The main ORM database owns the provider-independent one-time purchase state introduced by migration `d0e1f2a3b4c5`. It is separate from the legacy subscription billing store:

- `commerce_orders` stores immutable local-SKU terms plus current order and gift state; only a claim-token digest is retained.
- `commerce_payment_attempts` stores current provider-neutral attempt state and the highest applied provider sequence.
- `commerce_entitlements` stores one one-time entitlement per order without reading or mutating subscription state.
- `commerce_download_grants` stores exact asset allowlists, bounded use and expiry state, and a bearer-secret digest—never bytes or delivery URLs.
- `commerce_events` is an append-only per-order predecessor-linked mutation history.
- `commerce_replays` provides merchant-scoped durable idempotency without storing claim or grant bearer secrets.
- `commerce_checkouts` binds one account, local order and payment attempt to a pre-existing Polar sandbox product and provider checkout. It stores no provider credential or checkout client secret.
- `commerce_provider_events` journals the verified PII-minimised event projection, raw-body digest, bounded error, retry/dead-letter state, and processing timestamps. It stores no raw provider payload or receipt URL.
- `commerce_deliveries` stores account, entitlement and immutable asset bindings, token digest, completed byte intervals, request count, expiry and terminal state. It never stores a bearer token, asset bytes, passphrase, or offline-vault plaintext.

Account and recipient columns are indexed separately from merchant identity. Foreign and missing objects share the same `404` route result. The dedicated `FLUCTARA_COMMERCE_TOKEN_SECRET` derives replay-stable claim material and must remain independent of authentication signing keys. Migration `e1f2a3b4c5d6` adds the latter two tables after the provider-neutral commerce migration. Checkout status is informational; entitlement mutation still occurs through the existing transactional payment-event authority. Migration `f2a3b4c5d6e7` adds secure delivery-ticket custody. Purchase export is computed from provider-independent local history rather than stored as a second mutable authority.

## Dedicated Rights Authority

`FLUCTARA_RIGHTS_DB_PATH` isolates the CTX-RIGHTS authority from business records. Schema version 2 stores jobs and leases, per-component execution state, purpose decisions, restrictions and objections, coded legal holds, digest-only rectification evidence, and backup tombstones. Subject references exposed in receipts are derived with `FLUCTARA_PRIVACY_HMAC_KEY`; production requires an explicit key of at least 32 bytes.

The component manifest is versioned with every job. A worker refuses manifest drift, uses leases for crash recovery, and finalises only after every declared component has a terminal status. Receipts are value-free. Access and portability artefacts are rehydrated only if they reproduce the digest stored at first completion.

## Dedicated Delivery Evidence Authority

`FLUCTARA_DELIVERY_DB_PATH` isolates CTX-EVIDENCE delivery receipts from application, account, billing, mail and rights records. Each immutable receipt header starts an HMAC-SHA256 event chain. A separate authenticated checkpoint binds the current event count and head, making mutation, insertion, reordering, deletion and truncation detectable without storing waveform data.

Events retain declared, observed and explicitly unavailable evidence separately. Unavailable device telemetry never advances reconciled delivery state. Production derives a domain-separated receipt key from `FLUCTARA_PRIVACY_HMAC_KEY` and requires an explicit database path.

## Dedicated Intervention Evidence Graph Authority

`FLUCTARA_EVIDENCE_GRAPH_DB_PATH` isolates immutable intervention evidence graphs from application, account, billing, mail, rights and delivery records. The graph links exact pseudonymous profile, context, programme, package, compiler, qualification, receipt, measure, outcome, adverse-event, consent and claim-state references. Explicit absence, withdrawal, support and contradiction remain visible; the relation vocabulary has no causal edge and every graph declares `causal_conclusion=not_inferred`.

Read-only comparison reuses that store's owner-scoped, HMAC-verified immutable revision chain. It does not join delivery, qualification, claim or study databases, nor does it claim that a graph reference is the current external source state. A source-declared interval is presented only when the graph recorded valid endpoints; otherwise the interval and study inference remain unavailable. The digest-bound redacted comparison export contains no subject mapping, graph-local source IDs, parameter values, route names or interval values. Disabling comparison leaves graph history and the other stores untouched.

Raw subject identifiers exist only as keyed lookup material in a separate owner-scoped mapping table. Graph revisions contain random 128-bit subject pseudonyms. Pseudonymisation deletes the mapping but retains immutable evidence; later use of the same raw subject receives a new pseudonym. Whole-graph revisions bind the previous digest and an HMAC-authenticated chain head, making mutation, insertion, reordering, deletion and truncation detectable.

## Normalised Programme Catalogue

The programme catalogue uses dedicated normalised tables rather than `GenericStore`:

| Table                            | Authority                                                                 |
|----------------------------------|---------------------------------------------------------------------------|
| `programmes`                     | Stable owner-scoped programme identity and optimistic aggregate revision. |
| `programme_versions`             | Immutable canonical version content and SHA-256 digest.                   |
| `programme_version_states`       | Append-only lifecycle, withdrawal, and supersession history.              |
| `programme_assets`               | Immutable digest-addressed masters, variants, artwork, and documents.     |
| `programme_skus`                 | Local-only currency, integer minor amount, and tax metadata.              |
| `programme_collections`          | Stable collection identity and latest revision pointer.                   |
| `programme_collection_revisions` | Append-only ordered exact-version membership snapshots.                   |
| `programme_audit_events`         | Owner-scoped SHA-256 predecessor-linked operator history.                 |
| `programme_idempotency`          | Durable request digest and original response for mutation replay.         |

Alembic revision `c9d0e1f2a3b4` creates and reversibly removes these nine tables. Optimistic conditional updates prevent two expected-revision writers from both succeeding. Unique owner/identity, owner/digest, and owner/key indexes close duplicate races. Historical versions and collection revisions are never deleted by a lifecycle transition.

## Repository writes and pagination

Subclass `fluctara.db.repository.BaseRepository` and set `model_class` to
a mapped class with a single string primary key named `id`. Use a separate
session for unrelated work. A successful write commits the whole session.
Close the session when finished.

Use `create` for a new object or an insert pending in the same session.
Load a row with `get` before calling `update` on it. Detached objects,
rows from another session and rows scheduled for deletion are invalid
update targets. Invalid targets raise `ValueError` before commit and leave
pending changes with the caller. A failed commit or a failed lookup during
`delete` rolls back the transaction. Deleting a missing key returns `False`.

Use `list_all(limit=100, offset=0)` for descending ID order. The limit
must be an integer from 1 to 200. The offset must fit a nonnegative signed
64-bit integer. Invalid pages, including boolean arguments, raise
`ValueError` before a query can flush pending changes.

## Migrations

Alembic migrations live in `src/fluctara/db/migrations/`. Run Alembic from the
repository root, where `alembic.ini` lives. To generate a new migration after
modifying models:

``` bash
alembic revision --autogenerate -m "description"
alembic upgrade head
```

Online SQLite migrations enable `PRAGMA foreign_keys=ON` on their connection
before revisions run, matching the application ORM connection. An invalid new
child row fails instead of becoming detached from its parent. The pragma does
not repair an orphan already present; preserve that evidence and use the
isolated backup/rehearsal gate below before any production migration.
PostgreSQL retains its native foreign-key enforcement; offline SQL generation
does not open a connection.

When you start several replicas, run `alembic upgrade head` through a
direct PostgreSQL connection or use session pooling. Each online upgrade
holds one advisory lock per database and schema, including across commits.
A second startup waits for the writer. A positive `lock_timeout` limits
this wait. With the default setting of zero, the limit is five minutes.
If startup times out, check the active migration before you retry.

Revisions `d4e5f6a7b8c9` and `f6a7b8c9d0e1` build PostgreSQL indexes
concurrently. The latter keeps the highest row ID for each combination
of engine, entity type and entity ID. It commits after each batch of up
to 1,000 removals. Pause writes to `generic_store` during this upgrade
so a new duplicate cannot interrupt the unique index build.

A failure can leave committed batches and indexes in place. Back up the
database first. After an interruption, rerun the online upgrade. It checks
each existing index before it advances the revision. If it reports an
invalid index or different keys, inspect the named index and resolve the
conflict before you retry. For offline SQL, arrange exclusive access to
the migration process and preserve its transaction boundaries.

## Connection

By default, Fluctara uses SQLite for development:

``` python
# Default (in-memory or file-based SQLite)
DATABASE_URL = "sqlite:///fluctara.db"

# PostgreSQL for production
DATABASE_URL = "postgresql://user:pass@host/fluctara"
```

The connection is managed via SQLAlchemy's `sessionmaker` with scoped sessions for request isolation.

On first use, the service can create missing tables in an unversioned
database. SQLite groups the changes in one transaction. PostgreSQL uses
the same writer lock as an online migration. Opening a complete schema
needs no writer lock. If a database with `alembic_version` lacks a
required table, startup stops. Run `alembic upgrade head` before you
restart the service.

## Production SQLite Backup Gate

Use the operator CLI before deployments and migrations. It opens each
source for reading and compares its SQLite `data_version` twice on the
same connection. The second read holds a transaction open. When the
versions match, every file represents a committed state that existed at
the same instant. The CLI checks all sources before copying the first
file through SQLite's backup API.

If a source changes between the two reads, the CLI tries again for up to
a minute. A locked source gets three waits, about five seconds in total.
If there is still no common snapshot, no file is copied. Pause writers
and retry in an empty directory. Writers can continue in WAL
mode, but the log can grow until the copy finishes. With a rollback
journal, commits can wait for readers.

An operation that commits to two files separately can straddle the
snapshot. The deployment still stops the service and its timers before
it creates the restore point. Reconcile later erasures before you
return restored data to service.

Create a pre-deploy backup:

``` bash
fluctara ops sqlite-backup \
  --reason predeploy \
  --backup-root /var/backups/fluctara/predeploy/$(date -u +%Y%m%dT%H%M%SZ) \
  --database auth=/var/lib/fluctara/auth.db \
  --database billing=/var/lib/fluctara/billing.db \
  --database mail=/var/lib/fluctara/mail.db \
  --database rights=/var/lib/fluctara/rights.db \
  --database delivery=/var/lib/fluctara/delivery.db \
  --database evidence-graph=/var/lib/fluctara/evidence-graph.db \
  --database claim-lifecycle=/var/lib/fluctara/claim-lifecycle.db \
  --database app=/var/lib/fluctara/app.db
```

Verify the manifest before continuing:

``` bash
fluctara ops sqlite-verify-backup \
  --manifest /var/backups/fluctara/predeploy/<timestamp>/manifest.json
```

Each manifest records:

- schema version
- UTC creation time
- host
- operational reason
- role name
- source path
- backup path
- byte size
- SHA-256 checksum
- SQLite integrity-check result
- the source's journal mode (a backup file is a self-contained rollback-journal database; a restore gives a WAL source's database its WAL mode back, and a manifest written before this field restores as written)

Restore drills must use explicit targets:

``` bash
fluctara ops sqlite-restore \
  --manifest /var/backups/fluctara/predeploy/<timestamp>/manifest.json \
  --target auth=/tmp/fluctara-restore/auth.db \
  --target billing=/tmp/fluctara-restore/billing.db \
  --target mail=/tmp/fluctara-restore/mail.db \
  --target rights=/tmp/fluctara-restore/rights.db \
  --target delivery=/tmp/fluctara-restore/delivery.db \
  --target evidence-graph=/tmp/fluctara-restore/evidence-graph.db \
  --target claim-lifecycle=/tmp/fluctara-restore/claim-lifecycle.db \
  --target app=/tmp/fluctara-restore/app.db
```

The restore command refuses to overwrite an existing target unless `--replace` is supplied. Production recovery runbooks must treat `--replace` as a deliberate recovery action and must verify the target path before executing it.

## Production Migration Safety Gate

Live schema migrations must not run directly after a pull. Production deploys must run the safety gate first:

``` bash
fluctara ops sqlite-safety-gate \
  --reason premigration \
  --backup-root /var/backups/fluctara/premigration/<timestamp> \
  --staging-root /var/backups/fluctara/staging/<timestamp> \
  --database auth=/var/lib/fluctara/auth.db \
  --database billing=/var/lib/fluctara/billing.db \
  --database mail=/var/lib/fluctara/mail.db \
  --database rights=/var/lib/fluctara/rights.db \
  --database delivery=/var/lib/fluctara/delivery.db \
  --database evidence-graph=/var/lib/fluctara/evidence-graph.db \
  --database claim-lifecycle=/var/lib/fluctara/claim-lifecycle.db \
  --database app=/var/lib/fluctara/app.db \
  --migration-command "alembic upgrade head" \
  --smoke-command "python validation/scripts/smoke_test.py"
```

The gate restores the latest backup into staging files. It points the application, auth, billing, mail, rights, delivery, evidence-graph and claim-lifecycle database settings at the restored files. Each migration or smoke command has its own 60-minute limit. When a command times out, the gate stops it and skips the remaining checks. Keep the verified backup and use a fresh staging directory for another rehearsal. A failed rehearsal blocks the live migration and leaves the source databases untouched.

## Rollback and Restore Reconciliation

The rights schema uses additive tables and nullable columns. A code rollback may leave newer schema objects in place; older code must ignore them rather than attempting a destructive down-migration. Restore a pre-deploy snapshot only as a deliberate recovery action after verifying its manifest and rehearsing the exact eight-database set through `sqlite-safety-gate`.

Keep the restored service unavailable while you compare its deletion records against the independently retained current rights journal. A restored journal alone omits erasures made after the backup. For a portable bundle, run `ops recovery-drill` with `--rights-journal` and review the deletion check. Apply any outstanding erasures to all affected stores and verify the results before recording the controlled authority code. Escalate incomplete reconciliation to the operator. Take a new recovery point and repeat the drill before restoring access.

## Production Path Separation

Production deployments use separate code, data, backup, log, and secret paths:

| Concern                | Path                         |
|------------------------|------------------------------|
| Code                   | `/opt/fluctara/app`          |
| Persistent SQLite data | `/var/lib/fluctara`          |
| Backups                | `/var/backups/fluctara`      |
| Logs                   | `/var/log/fluctara`          |
| Secrets                | `/etc/fluctara/fluctara.env` |

The systemd service written by `deploy/setup.sh` mounts the application path read-only and grants write access only to data, log, and backup directories.

## Runtime Database Path Contract

The production environment file must define the separated SQLite paths:

``` bash
FLUCTARA_DB_PATH=/var/lib/fluctara/app.db
FLUCTARA_DB_URL=sqlite:////var/lib/fluctara/app.db
FLUCTARA_AUTH_DB_PATH=/var/lib/fluctara/auth.db
FLUCTARA_BILLING_DB_PATH=/var/lib/fluctara/billing.db
FLUCTARA_MAIL_DB_PATH=/var/lib/fluctara/mail.db
FLUCTARA_RIGHTS_DB_PATH=/var/lib/fluctara/rights.db
FLUCTARA_DELIVERY_DB_PATH=/var/lib/fluctara/delivery.db
FLUCTARA_EVIDENCE_GRAPH_DB_PATH=/var/lib/fluctara/evidence-graph.db
FLUCTARA_CLAIM_LIFECYCLE_DB_PATH=/var/lib/fluctara/claim-lifecycle.db
FLUCTARA_PRIVACY_HMAC_KEY=<at-least-32-random-bytes>
```

The auth API and account-security stores use `FLUCTARA_AUTH_DB_PATH` when it is set. That file owns users, password hashes, MFA state, refresh-token rotation rows, login lockout rows, WebAuthn public credentials and one-use ceremony challenges, per-account passkey security epochs, erased-account tombstones (opaque id, erasure time and the epoch at erasure, pruned after 30 days) that end an erased account's sessions, and the chained authentication security-event stream. WebAuthn credential rows contain only verifier material and authenticator metadata; the private key remains inside the user's authenticator. Opaque ceremony tokens are stored as SHA-256 hashes, expire after five minutes, and are atomically consumed. Registration challenges capture the current account epoch. A password change updates its hash, advances that epoch, and deletes outstanding registration challenges in one immediate SQLite transaction, so partial recovery state is rolled back on storage failure. Audit records retain user IDs plus keyed subject/client fingerprints, never raw email, source-address, user-agent, token, cookie, code, or password values. The positive contiguous sequence is included in each event MAC, so negative, gapped, or renumbered sequences fail integrity verification. If the variable is unset, the code falls back to `auth.db` beside `FLUCTARA_DB_PATH` for backward compatibility.

When opening an existing SQLite account database, Fluctara reads column names case-insensitively. It copies the creation time into `email_verified_at` only when adding that column to a legacy table. An existing null value keeps the account unverified. Account and email-change schema updates commit together. Session rotation and logout across all devices also work before the first passkey enrolment.

`FLUCTARA_BILLING_DB_PATH` is the configured billing store location reserved for durable billing records. Live billing remains blocked until the billing engine persists subscriptions, checkout sessions, invoices, grants, and webhook events there.

`FLUCTARA_MAIL_DB_PATH` is the configured mail store location reserved for sender identities, approved templates, preferences, consents, suppressions, outbox rows, inbound metadata, and delivery events. Production mail delivery must keep `FLUCTARA_MAIL_TRANSPORT=sink` and `FLUCTARA_MAIL_ALLOW_REAL_SEND=false` until provider readiness, controlled seed-message evidence, and legal/compliance review are complete.

`FLUCTARA_RIGHTS_DB_PATH` is the durable rights journal. Production refuses an implicit path, and rights initialisation refuses a missing or weak privacy HMAC key. The store must participate in every production backup, restore drill, and migration safety gate; copying only the main application database loses consent, restriction, receipt, hold, and tombstone authority.

`FLUCTARA_DELIVERY_DB_PATH` is the append-only delivery and synchronisation evidence authority. `FLUCTARA_EVIDENCE_GRAPH_DB_PATH` is the pseudonymous intervention lineage authority. Production refuses implicit paths for either, and both must participate in every backup, restore drill and migration safety gate. Copying only one evidence database breaks the exact provenance chain.

## Measurement Frame Evidence Store

Alembic revision `a3b4c5d6e7f8` adds the owner/tenant-scoped `evidence_frame_keys` idempotency authority, the `evidence_frames` canonical payload table and durable `evidence_migrations` receipts. The same model runs on SQLite and PostgreSQL. When an installed TimescaleDB extension is explicitly required by the operator, the frame table becomes a one-day-chunk hypertable on operational `received_at`. That column is not substituted for the frame's scientific clock-domain time.

Non-public canonical payload JSON is AES-GCM sealed through `FLUCTARA_PHI_ENCRYPTION_KEY` and revalidated against its SHA-256 plus indexed provenance on read. All reads, retention, deletion and exports require an exact owner and tenant scope. See [Evidence-store migration](../operations/evidence-store-migration.md) for measured capacity evidence, the no-dual-write cutover and rollback boundary.

## Operational control-plane store

Alembic revision `b4c5d6e7f8a9` adds the privacy-minimised operational store. `operational_observations` is the owner-scoped idempotent signal ledger; `operational_alerts` and `operational_pages` hold deduplicated incident and local page-outbox lifecycle state; `operational_projections` holds the current digest-only reconciled view; and `operational_reconciliations` holds replay receipts for complete-domain repairs.

The dashboard aggregates those durable tables directly. It does not reconstruct truth from Prometheus or raw logs. Retention removes bounded batches of expired observations, resolved alert/page pairs and old reconciliation receipts while preserving open incidents, pending pages and current projections. See [Operational observability and reconciliation](../operations/observability-reconciliation.md) for the privacy contract, SLO thresholds, producer rules and triage sequence.

## Connection Pooling and Non-Blocking Health Probes

Each service lifespan owns a recovery worker and a notification worker.
Each worker reuses one thread for its polling and closes its local SQLite
connections on that thread after the last in-flight operation. This keeps
routine polling independent of the request thread pool.

Overlapping servers in one process share database settings. The last
lifespan releases the ORM pool, mail queues and account stores opened by
these workers and the service. Existing stores supplied by an embedding
application remain its responsibility. Stop all lifespans before starting
the service with a different database directory. The installed service
check starts twice and requires both /live and /ready on each run.

Pooled ORM engines (file-backed SQLite and PostgreSQL) default to `pool_size=20`, `max_overflow=25` (45 connections total, exceeding FastAPI's default 40-thread anyio worker pool), and `pool_timeout=10.0` seconds. Operators can tune these limits via `FLUCTARA_DB_POOL_SIZE`, `FLUCTARA_DB_MAX_OVERFLOW`, and `FLUCTARA_DB_POOL_TIMEOUT_S`; invalid or non-positive values fail closed at engine initialisation. Plain in-memory SQLite (`sqlite:///:memory:`) and named shared-memory SQLite URIs (`sqlite:///file:...?mode=memory&cache=shared&uri=true`) use `SingletonThreadPool` without `QueuePool` sizing parameters or WAL, whereas file-backed SQLite URLs (including ordinary filenames containing substrings such as `mode=memory`) and PostgreSQL URLs keep `QueuePool` with the configured pool limits.

Calls that may wait long have 32 threads of their own (`fluctara.platform.waiting_threads`): connecting and disconnecting a device over `/ws/devices`, the first frame of a sensor, and the plan check of the paid routes, the paid sockets and the history lists. While they wait for a device or for the payment provider, the request threads stay free. Of the plan checks of one account eight wait at a time; the next ones take turns.

The `/health` route runs on the worker threadpool (`def health`) rather than the asyncio event loop, and `fluctara.ops.service_health.database_state` probes `QueuePool`-backed engines over a dedicated single-use `NullPool` connection bounded by `HEALTH_DB_PROBE_TIMEOUT_S` (1.0 s). Exhausting the shared application pool therefore cannot block the event loop or stall health checks. Synchronous SQLAlchemy route handlers run either as standard `def` endpoints or offload their ORM calls through `starlette.concurrency.run_in_threadpool` before awaiting asynchronous I/O, and `/ws/group` answers `ping` heartbeats before allocating a database session.
