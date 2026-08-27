.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Disaster Recovery Operations

Disaster recovery and provider exit
===================================

Fluctara creates an encrypted, provider-neutral recovery bundle and restores it
only into a new isolated drill target. The bundle is an application recovery
object, not a replacement for provider snapshots, PostgreSQL WAL/PITR, replica
promotion, object versioning or regional infrastructure. Production backup
policy and any live restore remain separate owner/operator decisions.

Recovery boundary
-----------------

A complete private plan covers every operational class:

* online SQLite databases or PostgreSQL custom-format logical archives;
* immutable object masters and programme passports;
* delivery and operational receipts;
* evidence exports;
* the catalogue/site build;
* queue and dead-letter exports; and
* bounded user exports.

Entitlements and payment state live in the database archive. The plan also
names every required secret/configuration environment reference, but never its
value. The plan itself is mode ``0600`` private operator material: commerce
canary identifiers and source paths do not enter the bundle manifest or drill
report.

Every payload is encrypted with AES-256-GCM. A separate HKDF-derived key
authenticates the manifest with HMAC-SHA-256. Plaintext and ciphertext sizes and
SHA-256 values are bound into the manifest. Payload names are ordinal, so the
bundle does not expose source paths. Directories are private and files are mode
``0600``.

Key custody
-----------

``recovery_key_env`` must contain standard base64 for exactly 32 bytes. Keep
that offline recovery key in a separately governed secret store. Do not put it
in a plan, command argument, repository, report, shell history or backup
directory. ``primary_key_env`` must be a different reference and must be absent
during the drill; this makes primary-key loss an explicit tested condition.

PostgreSQL URLs and S3-compatible access material are likewise read only from
named environment variables. ``pg_dump`` and ``pg_restore`` receive the URL in
``PGDATABASE``, never in process arguments. Provider errors are reduced to
controlled messages that contain no URL, credential or subprocess output.

Bundle creation
---------------

Validate the private plan against
``schemas/fluctara.recovery.v1.schema.json``. Set the recovery key and any
source-provider references through protected process configuration, then write
to a new append-only path:

.. code-block:: bash

   fluctara ops recovery-bundle \
     --plan /secure/fluctara/recovery-plan.json \
     --bundle-root /secure/backups/fluctara/20260827T220000Z

The command refuses an existing destination, a future or stale recovery point,
missing database/resource classes, symlinks, special files, object keys outside
the declared prefix, S3 objects without matching ``sha256`` metadata, invalid
SQLite integrity or a failed PostgreSQL custom export. Verify custody without
decrypting:

.. code-block:: bash

   fluctara ops recovery-verify \
     --plan /secure/fluctara/recovery-plan.json \
     --manifest /secure/backups/fluctara/20260827T220000Z/recovery-manifest.json

Isolated drill
--------------

Provision a fresh PostgreSQL target when the plan contains PostgreSQL. The
restore command deliberately omits ``--clean``: a non-empty target fails rather
than deleting an existing authority. Remove the primary key reference, expose
the separately governed recovery key and run:

.. code-block:: bash

   fluctara ops recovery-drill \
     --plan /secure/fluctara/recovery-plan.json \
     --manifest /secure/backups/fluctara/20260827T220000Z/recovery-manifest.json \
     --drill-root /srv/fluctara-recovery/drill-20260827 \
     --report /secure/evidence/recovery-drill-20260827.json

The drill authenticates every encrypted byte before decryption, restores all
declared databases and resource trees, runs SQLite integrity checks or
``pg_restore --list`` plus a fail-fast restore, and measures the complete
elapsed time. The report passes only when both the plan RPO and measured RTO are
within their bounds.

Application reconciliation
--------------------------

The restored database must contain the durable rights tombstone authority. Any
``pending_restore_reconciliation`` row fails the drill: an old backup may not
silently reintroduce erased data. Missing tombstone state also fails. The tool
does not mark tombstones reconciled or invent deletion authority.

The commerce canary uses the production ``CommerceStore`` and
``CommerceDelivery`` surfaces against the restored database and object tree. It
proves the active entitlement, lists the exact passport, creates and consumes a
fresh isolated download grant, reads the complete object, verifies its byte
length and SHA-256, and creates the provider-independent purchase export. The
report contains only counts and digests, never account, order, entitlement or
asset identifiers.

Continuity steps are emitted as ``prepared_not_sent``. The tool never pages,
sends mail, changes DNS, updates a status page or claims service restoration.
The operator separately reviews and sends the approved incident-open,
service-recovery and incident-close communications.

Rollback and evidence
---------------------

After reviewing the report, remove only the marker-owned drill tree:

.. code-block:: bash

   fluctara ops recovery-rollback \
     --drill-root /srv/fluctara-recovery/drill-20260827

Rollback refuses filesystem roots, unmarked directories, invalid/unreadable
markers and any directory that also carries a bundle marker. It never deletes
the bundle or report. Retain the authenticated manifest, redacted report,
provider snapshot/PITR evidence and operator decision under the applicable
private retention policy.

Qualification and limits
------------------------

Focused CI exercises real SQLite online backup, encryption, isolated restore,
rights checks, one-time commerce state, full asset delivery, purchase export,
PostgreSQL tool-process adapters, S3-compatible export behaviour, corruption,
key loss, RPO/RTO and rollback. Every new production owner has exact 100 percent
statement and branch coverage. This local evidence does not measure a live
provider, region, DNS cutover, customer communication or production RPO/RTO;
those require a separately authorised timed infrastructure drill.
