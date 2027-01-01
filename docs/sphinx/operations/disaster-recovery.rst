.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
.. © Code 2020–2027 Miroslav Šotek. All rights reserved.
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

Use named environment variables for PostgreSQL URLs and S3 credentials. For
native PostgreSQL archives, install the ``postgres`` extra and compatible
``pg_dump`` and ``pg_restore`` clients. Match the clients to the server major
version and rehearse any version change on isolated copies. Specify a host and
database in a ``postgresql://`` or ``postgresql+psycopg://`` URL. A Unix
socket directory can be the ``host`` option. Use a single value for each
connection setting. The drill refuses conflicting settings, service
indirection and options without a libpq environment variable.

Use one stable server for each URL. A host list could send the empty-database
check and the restore to different servers. Start the recovery command without
libpq connection defaults in its environment, including ``PGPORT``,
``PGHOSTADDR`` and ``PGSERVICE``. Put connection settings in the named URLs
instead. The command refuses inherited defaults and leaves the caller's
environment unchanged.

Native clients receive the database name through ``PGDATABASE`` and the other
settings through their respective libpq environment variables. Keep the
process environment private. No URL or credential appears in command
arguments. Provider errors omit the URL, credentials and subprocess output.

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

Provision a fresh, dedicated database for each PostgreSQL target. The drill
checks for existing user relations before writing. It runs ``pg_restore`` in a
single transaction and never requests ``--clean``. A failed restore leaves
that transaction unapplied. A later failed check leaves the isolated database
in place. Review and retire it separately because filesystem rollback only
removes the drill tree. Remove the primary key reference, expose the
separately governed recovery key and run the drill.

.. code-block:: bash

   fluctara ops recovery-drill \
     --plan /secure/fluctara/recovery-plan.json \
     --manifest /secure/backups/fluctara/20260827T220000Z/recovery-manifest.json \
     --rights-journal /secure/rights/current.db \
     --drill-root /srv/fluctara-recovery/drill-20260827 \
     --report /secure/evidence/recovery-drill-20260827.json

The drill authenticates every encrypted byte before decryption, restores all
declared databases and resource trees, runs SQLite integrity checks or
``pg_restore --list`` plus a fail-fast restore, and measures the complete
elapsed time. The report passes only when both the plan RPO and measured RTO are
within their bounds.

Application reconciliation
--------------------------

Supply the current SQLite rights journal with ``--rights-journal``. Keep this
file under separate custody outside both the bundle and the drill directory.
Use a consistent copy that includes committed changes in the write-ahead log,
or read the current journal directly. The drill opens it read-only. The v1
plan and manifest stay unchanged.

A backup taken before an erasure can have zero pending records and still
contain the account. The drill compares the full deletion records in the
restored database named by ``deletion_guard.database_role`` with the current
journal. Each tombstone must match on both sides, including the subject
reference, component, source job, timestamps and operator decision. Creation
and reconciliation must both have happened by the recovery point. A pending,
incomplete, missing or changed record blocks the restore.

Read the state of ``deletion_tombstone_reconciliation`` before its count. A
failed check counts distinct conflicting tombstone IDs without listing them.
Failure with count zero means the drill could not establish a comparison, for
example because the journal is missing, unreadable or inside the restored
tree. Omitting the option still produces a failed report and exit status ``1``
after an otherwise successful restore.

Keep a failed copy isolated. Apply the outstanding erasures to every affected
store under the approved recovery procedure. Verify the results, record the
reconciliation, take a fresh backup and repeat the drill. The drill itself
never erases accounts or marks deletions complete.

The drill cannot establish whether an operator supplied a stale copy. Verify
the journal's origin and completeness through cutover. Pause writes for the
final comparison and keep them paused through cutover. Repeat the check if the
journal changes.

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

The recovery tests exercise SQLite online backup, encryption, isolated
restore, deletions after backup, entitlement checks, full delivery, purchase
export, S3-compatible export behaviour, corruption, key loss, timing and
rollback. The PostgreSQL suite checks a real custom archive on disposable
databases, including refusal of an occupied target. A separate infrastructure
drill is needed to measure provider recovery time and data loss, rehearse DNS
cutover or contact customers.
