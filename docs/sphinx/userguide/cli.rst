.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
.. © Code 2020–2027 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — CLI user guide documentation

CLI Reference
=============

Fluctara provides a command-line interface for server management, audio
generation, device calibration, deterministic adapter replay conformance,
device bench qualification, smartwatch edge-sync replay, and local encrypted
edge-runtime custody.
The entry point is the ``fluctara``
command (installed via ``pip install -e .``).

Global Options
--------------

.. code-block:: text

   fluctara --version    Print version and exit
   fluctara --help       Show help message

Commands
--------

serve
^^^^^

Start the FastAPI server with uvicorn:

.. code-block:: bash

   fluctara serve

The server binds to ``0.0.0.0:8000`` by default. Configuration options
are set via environment variables or ``src/fluctara/config.py``.

generate
^^^^^^^^

Generate an audio session and write it to a WAV file:

.. code-block:: bash

   fluctara generate -o SESSION.wav [options]

.. list-table::
   :header-rows: 1
   :widths: 25 15 60

   * - Flag
     - Default
     - Description
   * - ``-o, --output``
     - (required)
     - Output WAV file path
   * - ``-d, --duration``
     - 60
     - Duration in seconds
   * - ``--carrier``
     - 400
     - Carrier frequency in Hz
   * - ``--beat``
     - 10
     - Binaural beat frequency in Hz
   * - ``--noise``
     - (none)
     - Noise type: ``white``, ``pink``, ``brown``, ``blue``, ``violet``
   * - ``--noise-amp``
     - 0.15
     - Noise amplitude (0–1)

**Examples:**

.. code-block:: bash

   # 10 Hz alpha session, 5 minutes
   fluctara generate -o alpha.wav --carrier 400 --beat 10 -d 300

   # 40 Hz gamma with pink noise, 1 hour
   fluctara generate -o gamma.wav --carrier 250 --beat 40 \
     --noise pink --noise-amp 0.1 -d 3600

   # 2 Hz delta for sleep, brown noise, 30 minutes
   fluctara generate -o sleep.wav --carrier 250 --beat 2 \
     --noise brown --noise-amp 0.25 -d 1800

calibrate
^^^^^^^^^

Run EEG baseline calibration:

.. code-block:: bash

   fluctara calibrate [options]

.. list-table::
   :header-rows: 1
   :widths: 25 15 60

   * - Flag
     - Default
     - Description
   * - ``--duration``
     - 10
     - Calibration duration in seconds (> 0)
   * - ``--sample-rate``
     - 256
     - EEG sample rate in Hz (64–4 096)

The calibration records resting-state EEG and computes per-band power
baselines used by the EVS scoring engine. It sizes the FFT analyser and
chunks to the per-rate power-of-two window (``band_power_window``, such as
256 samples at 250–256 Hz, 512 at 500 Hz, and 1 024 at 1 000 Hz), drops any
trailing partial window, and exits non-zero if ``--sample-rate`` is outside
64–4 096 Hz or ``--duration`` yields fewer than one full window.

conformance
^^^^^^^^^^^

Run a versioned vendor-neutral adapter replay suite and optionally write its
canonical hash-bound receipt:

.. code-block:: bash

   fluctara conformance \
     --fixture tests/fixtures/conformance_suite_v1.json \
     --output replay-conformance-receipt.json

``--json`` prints canonical receipt JSON. The command exits non-zero when the
suite is malformed, a lifecycle transition fails, a pathology outcome differs
from its expectation, or receipt construction fails. A passing result is
``replay`` evidence only. It cannot qualify physical hardware, firmware, a
site, calibration, protocol, safety or human effect. See
:doc:`../api/device_conformance`.

edge-sync
^^^^^^^^^

Replay the versioned smartwatch edge-node sync fixture and optionally write its
canonical hash-bound receipt:

.. code-block:: bash

   fluctara edge-sync \
     --fixture tests/fixtures/edge_sync_suite_v1.json \
     --output edge-sync-receipt.json

``--json`` prints canonical receipt JSON. The replay covers permissions,
bounded offline buffering, relay acknowledgements, duplicates, corrections,
clock epochs, retention and cursor reset. A passing receipt remains documented
architecture and replay evidence only; see :doc:`../api/edge_sync`.

device-bench
^^^^^^^^^^^^

Record, replay and evaluate physical device sessions on the bench, and derive
each device path's qualification rung from committed evidence:

.. code-block:: bash

   fluctara device-bench procedures
   fluctara device-bench inventory --entry-id ... --device openbci_cyton --unit-serial ... \
     --received-on 2026-12-04 --acquisition loan --supplier ... --output inventory.json
   fluctara device-bench capture --device openbci_cyton --serial-port /dev/ttyUSB0 \
     --capture-id ... --duration-s 600 --unit-serial ... --firmware-version ... \
     --site-id ... --output capture.json
   fluctara device-bench replay --capture capture.json
   fluctara device-bench evaluate --capture capture.json --record-id ... \
     --operator-id ... --limitation "..." --output record.json
   fluctara device-bench verify inventory.json record.json
   fluctara device-bench ladder

Every subcommand writes a new file and refuses to overwrite one; a capture is
written readable by its owner only. ``--synthetic-board`` rehearses the bench
on BrainFlow's synthetic board, and such a capture can never pass. ``replay``
exits non-zero on any frame mismatch or failed receipt, ``evaluate`` unless the
verdict is ``pass``, and ``verify`` when any file fails validation, seal or
signature. ``ladder`` reads ``operations/evidence/device_bench/`` unless
``--evidence`` names another directory. See :doc:`../api/device_bench`.

edge runtime
------------

The privacy-sovereign edge runtime has a separate local process entry point so
that its database key is never mixed with the server command surface:

.. code-block:: bash

   python -m fluctara.edge_runtime \
     --database edge.db \
     --key-file /path/from/secure-storage/edge.key \
     --runtime-id approved-client-1 \
     --trusted-keys trusted-package-keys.json \
     status

The key file contains exactly 32 raw bytes or 64 hexadecimal characters.
``trusted-package-keys.json`` is a non-empty mapping from release key IDs to
base64-encoded Ed25519 public keys. Do not place either file in the repository.

Available operations are ``status``, ``install``, ``compile``, ``stop``,
``sync-batch``, ``acknowledge`` and ``delete``. JSON input is validated against
the same closed records as the embedded API. For example:

.. code-block:: bash

   python -m fluctara.edge_runtime [shared options] \
     install --update signed-update.json --attestation host-proof.json
   python -m fluctara.edge_runtime [shared options] \
     compile --request exact-compilation-request.json
   python -m fluctara.edge_runtime [shared options] \
     sync-batch --policy owner-purpose-policy.json

Every invocation opens and verifies encrypted custody in safe ``idle`` state.
The ``compile`` command proves that one exact request compiles but does not leave
output running after the process exits. Approved applications that regulate a
live session keep ``EdgeRuntime`` in-process and retain their own permission,
output and stop controls. See :doc:`../api/edge_runtime` for custody, recovery,
attestation and selective-disclosure boundaries.

ops evidence artefacts
^^^^^^^^^^^^^^^^^^^^^^

The ops commands that write an evidence artefact never overwrite one:
``recovery-drill --report``, ``audio-routing-inventory --output``,
``audio-routing-probe --receipt``, ``evidence-migrate --receipt``,
``evidence-rollback --receipt``, ``evidence-export --output``,
``phi-reseal --receipt`` and ``partner-keys-migrate --receipt``. An existing
artefact path, or a temporary file left
beside it by an interrupted write, is refused before the command does any work,
so a migration, rollback, drill, probe or re-seal never runs only to end without
its record.

ops user-statistics-snapshot
^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Record today's aggregate account counts in ``app.db``, once per UTC day. The
auth and billing stores are read read-only and only counts are printed, as one
JSON line. A second run on the same day keeps the first snapshot and prints
``"created": false``. A missing or unreadable store ends the command with
status 2 and writes nothing. The ``fluctara-user-statistics.timer`` systemd unit
runs it daily; see :doc:`../api/public-statistics`.

.. code-block:: bash

   fluctara ops user-statistics-snapshot

ops sqlite-backup
^^^^^^^^^^^^^^^^^

Create verified online backups of one or more SQLite databases. This command
uses SQLite's backup API, writes one backup file per role, and creates a
``manifest.json`` containing file sizes, SHA-256 checksums, integrity-check
results, host, timestamp, and operational reason.

The command holds a common read point across the files. If a source
changes meanwhile, it tries again for up to a minute. A locked source
gets three waits, about five seconds in total. Without a common read
point the command stops before it copies any file. Pause writers and
retry in an empty directory. For an operation that spans
separate commits, stop the service and its jobs before taking the backup.
Use only a complete set with a verified manifest.

.. code-block:: bash

   fluctara ops sqlite-backup \
     --reason predeploy \
     --backup-root /var/backups/fluctara/predeploy/2026-06-26T2200Z \
     --database auth=/var/lib/fluctara/auth.db \
     --database billing=/var/lib/fluctara/billing.db \
     --database mail=/var/lib/fluctara/mail.db \
     --database app=/var/lib/fluctara/app.db

Use this before production deploys and migrations. Do not copy live SQLite files
with ``cp`` or ``rsync`` while the service is running.

ops recovery-bundle, recovery-verify, recovery-drill, recovery-rollback
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Create an encrypted provider-neutral bundle, authenticate it without
decrypting, restore it into a new isolated target, reconcile privacy and
commerce continuity, then remove only that marker-owned drill target:

.. code-block:: bash

   fluctara ops recovery-bundle \
     --plan /secure/recovery-plan.json \
     --bundle-root /secure/backups/fluctara/20260827T220000Z
   fluctara ops recovery-verify \
     --plan /secure/recovery-plan.json \
     --manifest /secure/backups/fluctara/20260827T220000Z/recovery-manifest.json
   fluctara ops recovery-drill \
     --plan /secure/recovery-plan.json \
     --manifest /secure/backups/fluctara/20260827T220000Z/recovery-manifest.json \
     --rights-journal /secure/rights/current.db \
     --drill-root /srv/fluctara-recovery/drill-20260827 \
     --report /secure/evidence/recovery-drill-20260827.json
   fluctara ops recovery-rollback \
     --drill-root /srv/fluctara-recovery/drill-20260827

Pass the current SQLite rights journal with ``--rights-journal``. Keep it
separate from the bundle and restored files. A missing journal or a deletion
absent from the backup fails the drill, even if the backup has no pending
erasures. Keep the target isolated until all checks pass.

Plans contain environment-variable names, never secret values. A passing drill
requires primary-key loss, authenticated payload checksums, complete database
and resource restore, matching records of completed erasures, an
active-entitlement download and purchase export, and measured RPO/RTO
compliance. No command sends continuity messages or changes live
infrastructure. See
:doc:`../operations/disaster-recovery` for the complete contract and operator
boundary.

ops sqlite-verify-backup
^^^^^^^^^^^^^^^^^^^^^^^^

Verify every file referenced by a backup manifest. Verification checks manifest
schema, file presence, byte size, SHA-256 digest, and SQLite
``PRAGMA integrity_check``.

.. code-block:: bash

   fluctara ops sqlite-verify-backup \
     --manifest /var/backups/fluctara/predeploy/2026-06-26T2200Z/manifest.json

The command exits with status ``0`` only when every referenced backup is intact.

ops sqlite-restore
^^^^^^^^^^^^^^^^^^

Restore a verified manifest into explicit target database paths. A target must
be supplied for every manifest role so restore drills cannot skip the auth or
billing database by accident. Existing targets are refused unless ``--replace``
is passed. A database whose source ran in WAL mode is restored in WAL mode.

.. code-block:: bash

   fluctara ops sqlite-restore \
     --manifest /var/backups/fluctara/predeploy/2026-06-26T2200Z/manifest.json \
     --target auth=/tmp/fluctara-restore/auth.db \
     --target billing=/tmp/fluctara-restore/billing.db \
     --target mail=/tmp/fluctara-restore/mail.db \
     --target app=/tmp/fluctara-restore/app.db

Use ``--replace`` only after confirming the target path is a restore-drill or
planned recovery location, not the live production path.

ops sqlite-safety-gate
^^^^^^^^^^^^^^^^^^^^^^

Run the production migration safety gate. The command creates a verified backup,
restores every database into a staging directory, runs an optional migration
rehearsal command against the restored ``app`` database, and then runs optional
smoke commands. The live database paths are not used as migration targets.

.. code-block:: bash

   fluctara ops sqlite-safety-gate \
     --reason premigration \
     --backup-root /var/backups/fluctara/premigration/2026-06-26T2200Z \
     --staging-root /var/backups/fluctara/staging/2026-06-26T2200Z \
     --database auth=/var/lib/fluctara/auth.db \
     --database billing=/var/lib/fluctara/billing.db \
     --database mail=/var/lib/fluctara/mail.db \
     --database app=/var/lib/fluctara/app.db \
     --migration-command "alembic upgrade head" \
     --smoke-command "python validation/scripts/smoke_test.py"

The migration command and each smoke command have 60 minutes apiece. A timeout
stops that command and ends the rehearsal with a non-zero exit status. The
gate keeps the verified backup. Use a new staging directory before retrying.
Python callers can set a shorter positive ``timeout_seconds`` on an individual
``CommandSpec``.

During command execution the gate sets:

- ``FLUCTARA_GATE_MANIFEST``
- ``FLUCTARA_GATE_STAGING_ROOT``
- ``FLUCTARA_GATE_DB_<ROLE>``
- ``FLUCTARA_DB_PATH`` and ``FLUCTARA_DB_URL`` for the restored ``app`` DB

The command exits non-zero if backup, manifest verification, restore, migration
rehearsal, or any smoke command fails.

ops mail-readiness
^^^^^^^^^^^^^^^^^^

Check the mail-provider readiness gates before enabling real SMTP delivery. The
command verifies MX, SPF, DMARC, DKIM, SMTP STARTTLS, IMAP TLS, role-mailbox
inventory evidence, legal-review evidence, and controlled seed-message
evidence. It refuses ``FLUCTARA_MAIL_ALLOW_REAL_SEND=true`` unless all
activation evidence is supplied.

.. code-block:: bash

   fluctara ops mail-readiness \
     --domain fluctara.com \
     --smtp-host mail.webhouse.sk \
     --imap-host mail.webhouse.sk \
     --output /var/backups/fluctara/evidence/mail-readiness.json \
     --json

Use ``--seed-evidence`` only with an internal evidence file captured from a
controlled test message. That file must contain ``Authentication-Results``,
``dmarc=pass``, at least one of ``dkim=pass`` or ``spf=pass``, and a message ID.
Use ``--role-mailbox-inventory`` and ``--legal-review`` with internal evidence
files for controlled activation gates. Use ``--require-real-send-ready`` in
production gates that must fail until all activation evidence is present. The
command never sends email.

ops mail-intake-once
^^^^^^^^^^^^^^^^^^^^

Poll one bounded IMAP role-mailbox batch. The command fails closed unless
``FLUCTARA_IMAP_ALLOW_REAL_POLL=true``, TLS is required, the role is allowlisted,
role credentials are configured, and the mail-readiness JSON report has
``deployment_safe`` and ``dns_tls_ready`` set. The mailbox is read without
changing flags, and each run takes the oldest messages not yet ingested.

.. code-block:: bash

   fluctara ops mail-intake-once \
     --role support \
     --limit 10 \
     --readiness-report /var/backups/fluctara/evidence/mail-readiness.json

Inbound mail creates review events, bounce suppressions, and hash-only metadata.
It never auto-executes support, billing, privacy, or security actions.

ops audio-routing-inventory
^^^^^^^^^^^^^^^^^^^^^^^^^^^

Inspect the exact PipeWire playback and capture nodes named by a private routing
plan. This command emits no audio and writes a mode-0600 inventory artefact.

.. code-block:: bash

   fluctara ops audio-routing-inventory \
     --plan /var/lib/fluctara/calibration/studio-eight-channel.json \
     --output /var/lib/fluctara/evidence/studio-eight-channel-inventory.json

ops audio-routing-probe
^^^^^^^^^^^^^^^^^^^^^^^

Measure a physical 2-, 4-, or 8-route setup using a bounded sequential probe.
The command refuses incompatible endpoint formats, concurrent playback in
exclusive mode, implicit downmixing, missing routes and receipt overwrites.

.. code-block:: bash

   fluctara ops audio-routing-probe \
     --plan /var/lib/fluctara/calibration/studio-eight-channel.json \
     --receipt /var/lib/fluctara/evidence/studio-eight-channel-receipt.json

Raw capture is deleted by default. ``--raw-capture`` is accepted only when the
plan explicitly enables retention and always creates a new mode-0600 file.

ops audio-routing-verify
^^^^^^^^^^^^^^^^^^^^^^^^

Verify that a routing receipt is intact and bound to the exact plan digest.

.. code-block:: bash

   fluctara ops audio-routing-verify \
     --plan /var/lib/fluctara/calibration/studio-eight-channel.json \
     --receipt /var/lib/fluctara/evidence/studio-eight-channel-receipt.json

ops phi-reseal
^^^^^^^^^^^^^^

Seal stored plaintext rows of every store that seals protected health
information at rest, for example rows written before a store started sealing
or while no key was set. Without ``--apply`` the command only counts the rows;
with it, ``FLUCTARA_PHI_ENCRYPTION_KEY`` must be set. Each row is sealed only if
it still holds the payload that was read, so rows the service rewrites
meanwhile keep their new value, and ``updated_at`` is unchanged. The command
refuses an engine whose classes disagree on sealing, and an existing receipt
before it reads or seals any row. The pass covers sealing ``generic_store`` engines as well as ``self_tracking_periods`` and ``self_tracking_events``. Pass ``--max-batches`` to bound work per run and repeat until ``remaining_plaintext_rows`` reaches 0. ``completed: true`` (``completion_scope: "live_sql_rows"``) qualifies live SQL column values; physical retirement of pre-seal plaintext in SQLite WAL frames and freelist pages is reported separately under ``storage_retirement``. After live rows reach 0, quiesce active database connections (readers and writers) and run ``fluctara ops phi-reseal --apply --vacuum`` until ``storage_retirement.wal_checkpoint_truncated`` and ``storage_retirement.vacuum_executed`` are both ``true`` (pre-migration backups follow the operator retention-rotation policy). The receipt holds counts, target names, storage-retirement status, and engine names only.

.. code-block:: bash

   fluctara ops phi-reseal --receipt /var/lib/fluctara/evidence/phi-reseal-dry-run.json
   fluctara ops phi-reseal --apply --batch-size 500 \
     --receipt /var/lib/fluctara/evidence/phi-reseal-applied.json

ops partner-keys-migrate
^^^^^^^^^^^^^^^^^^^^^^^^

Replace the plaintext partner API keys that the integration hub stored before
keys were hashed at rest. A partner key is now shown once, when it is issued or
rotated, and the store keeps only its public id and an HMAC-SHA256 digest keyed
from ``FLUCTARA_AUTH_SECRET``. Without ``--apply`` the command only counts the
rows that still hold a plaintext key; with it, at most ``--batch-size`` rows are
converted per run, so repeat it until the receipt shows ``remaining`` 0. Every
converted key keeps working, and a key on a row not yet converted also keeps
working until then. The receipt and the printed line hold counts only, never a
key.

.. code-block:: bash

   fluctara ops partner-keys-migrate --receipt /var/lib/fluctara/evidence/partner-keys-dry-run.json
   fluctara ops partner-keys-migrate --apply --batch-size 100 \
     --receipt /var/lib/fluctara/evidence/partner-keys-applied-1.json

Partner keys depend on ``FLUCTARA_AUTH_SECRET``. When it is rotated, list the
old value in ``FLUCTARA_AUTH_SECRET_PREVIOUS`` until every partner has called
once: each key made under it is accepted and re-keyed under the new secret.
Operators rotate a partner key with
``POST /api/v1/hub/partners/{partner_id}/api-key/rotate`` and revoke it with
``DELETE /api/v1/hub/partners/{partner_id}/api-key``.

A migration counts only rows converted by that invocation. If a second
operator rotates a key or completes the same migration during the write,
the first invocation preserves the winning key and recounts the remaining
plaintext rows. Retry after a failed write to finish the migration.

Operators can inspect a partner's subscriptions with
``GET /api/v1/hub/webhooks/{partner_id}``. The list follows registration order
and skips missing records and records belonging to another partner. Keep
the response private because it contains webhook signing secrets. The
Python integration hub returns independent partner and webhook snapshots.
Editing a returned event list leaves the subscription unchanged.

The ``/api/v1/hub`` operator routes reject unknown fields, non-string values,
ASCII control characters, and blank tokens with HTTP 422 before changing
stored partners or webhook rosters. ``POST /api/v1/hub/partners`` requires a
non-blank ``name``, a whitespace-free ``tier`` token (default ``sandbox``;
unrecognised tiers default to 100 requests per hour), and either an empty
``contact_email`` or a ``local@domain`` address without spaces.
``POST /api/v1/hub/webhooks`` requires a whitespace-free ``partner_id``, an
``http`` or ``https`` callback ``url`` with an explicit hostname, and a list of
whitespace-free event tokens (which may be empty). Path identifiers
(``partner_id``, ``webhook_id``, ``template_id``), the ``tier`` query parameter on
``PATCH /api/v1/hub/partners/{partner_id}/tier``, and an explicitly supplied
``category`` filter on ``GET /api/v1/hub/templates`` must likewise be non-blank
tokens without spaces or control characters.
