.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Evidence Store Migration Operations

Evidence-store migration
========================

This runbook governs the canonical ``fluctara.frame.v1`` measurement-frame
store. It does not migrate the auth, billing, mail, rights, delivery-receipt or
intervention-graph SQLite authorities. Those databases stay within the existing
seven-database backup boundary until their own adapters and drills exist.

Storage contract
----------------

``evidence_frame_keys`` is the ordinary-table idempotency authority. Its unique
``(owner_id, tenant_scope, frame_id)`` key prevents a nullable-tenant mismatch
between SQLite and PostgreSQL. ``evidence_frames`` contains the canonical frame
payload and its indexed provenance. Its composite primary key includes
``received_at``, which permits Timescale hypertable conversion without pretending
that scientific ticks from unrelated clock domains can be compared.

Every operation requires an owner and applies one exact tenant scope. The store
never offers an unscoped list, export, retention or deletion operation. The
payload retains the frame's source, purpose authorisations, privacy class,
quality, calibration, transformation and scientific-time provenance. Indexed
copies of those fields are verified against the payload on every read.

Non-public payloads use the existing ``FLUCTARA_PHI_ENCRYPTION_KEY`` AES-GCM
field-sealing boundary. Production writes fail closed when that key is absent.
Receipts contain database fingerprints and SHA-256 values, not URLs, usernames,
passwords, payloads or encryption material.

Capacity qualification
----------------------

The 2026-08-09 local qualification used 1,000 copies of the real 1,057-byte
environment ``SignalFrame`` fixture, each with a distinct frame identity and
receipt timestamp. Fixture canonical payloads span 852–1,270 bytes; their mean
is 1,113.5 bytes. Results are host-specific engineering evidence, not a public
traffic forecast:

.. list-table::
   :header-rows: 1

   * - Target
     - Insert result
     - Indexed 1,000-row query
     - Stored relation/file bytes
   * - SQLite file, Python 3.12
     - 1,000 rows in 6.180306 s; 161.804 frames/s
     - 0.036738 s
     - 2,543,616
   * - TimescaleDB 2.27.1 on PostgreSQL 16, local Docker
     - 1,000 rows in 2.999999 s; 333.333 frames/s
     - 0.033599 s
     - 507,904 across frame and key relations; one daily chunk

The test budget is 30 seconds for 1,000 SQLite inserts and 5 seconds for the
indexed query. Production sizing must rerun the same workload with its real
frame-size distribution, concurrency, network, encryption, retention and HA
topology. No retention duration is invented here: privacy/record policy supplies
an owner-specific cutoff, and the application deletes bounded batches of at most
10,000 rows until zero remain. Automatic database-wide retention is deliberately
disabled because it cannot express owner/purpose/legal-hold differences.

Cutover
-------

Provider provisioning, extension installation, production credentials, backup
policy and HA topology require separate owner/operator approval. The migration
CLI only configures a hypertable when the ``timescaledb`` extension already
exists. It uses one-day chunks and leaves compression/retention policy unset.

1. Freeze frame writes at the source. There is no dual-write mode: two writable
   authorities would make deletion, correction and provenance ambiguous.
2. Prove the existing SQLite safety gate and provision PostgreSQL backups/PITR.
3. Put the source and target SQLAlchemy URLs in protected environment variables.
   Do not pass credentials in command arguments or write them into receipts.
4. Run the cutover into a fresh append-only backup and receipt path:

   .. code-block:: bash

      export FLUCTARA_EVIDENCE_SOURCE_DB_URL='sqlite:////var/lib/fluctara/app.db'
      export FLUCTARA_EVIDENCE_TARGET_DB_URL='postgresql+psycopg://...'
      fluctara ops evidence-migrate \
        --migration-id 2026-08-09-production-1 \
        --backup-root /var/backups/fluctara/evidence/20260809T000000Z \
        --require-timescale \
        --receipt /var/backups/fluctara/evidence/20260809T000000Z/cutover.json

5. Require ``state=complete``, equal source/target SHA-256 values and equal row
   counts. The command snapshots the source again after copying; any concurrent
   source write fails the cutover and removes rows introduced by that attempt.
6. Exercise owner isolation, export, retention, deletion and application smoke
   on the target before changing ``FLUCTARA_DB_URL``. Only the operator changes
   the production URL and unfreezes writes.

Rollback and recovery
---------------------

Before target writes begin, switching back to the frozen SQLite source is the
cutover rollback. Remove only rows introduced by the migration:

.. code-block:: bash

   fluctara ops evidence-rollback \
     --migration-id 2026-08-09-production-1 \
     --receipt /var/backups/fluctara/evidence/20260809T000000Z/rollback.json

Pre-existing identical target rows are not tagged as imported and survive this
rollback. The SQLite online-backup manifest remains the source recovery object.
The PostgreSQL/Timescale provider must supply base backups, WAL/PITR, replicas,
promotion and regional recovery; the application does not claim to be an HA
orchestrator. The live parity test terminates a real pooled PostgreSQL backend
and proves ``pool_pre_ping`` reconnects before the next query. A provider/node/
region recovery-time claim remains blocked until a separately authorised
provider recovery drill measures it.

Owner export
------------

``evidence-export`` writes a mode-0600, bounded page containing plaintext
canonical frames plus a SHA-256 over their chronological projection. It is a
data-portability/reconciliation surface, not a database backup replacement:

.. code-block:: bash

   export FLUCTARA_EVIDENCE_DB_URL='postgresql+psycopg://...'
   fluctara ops evidence-export \
     --owner-id account-123 \
     --tenant-id tenant-456 \
     --database-url-env FLUCTARA_EVIDENCE_DB_URL \
     --start 2026-08-01T00:00:00Z \
     --end 2026-09-01T00:00:00Z \
     --limit 1000 \
     --output /secure/export/account-123-0001.json

Split the receipt-time range when ``truncated`` is true. Never place
exports in public artefacts, logs or deployment directories.

Qualification
-------------

The focused CI gate runs public store, migration, rollback and Timescale
configuration surfaces against real SQLite files and a disposable PostgreSQL
service. It proves custody-corruption refusal, concurrent source-write refusal,
missing-receipt cleanup, transaction rollback, extension absence, cross-dialect
copy and timezone handling. Combined line and branch coverage for the evidence
store and migration module must remain at least 99.5 percent. Tests must use
real database state and public production contracts; mock-only, import-only,
private-helper and coverage-exclusion cases do not qualify.
