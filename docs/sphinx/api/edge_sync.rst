.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — edge sync documentation

Smartwatch Edge Sync
====================

The smartwatch edge-sync kit defines a vendor-neutral edge-node architecture,
an explicit platform-feasibility matrix, and deterministic recovery replay. It
models permissions, bounded offline buffers, phone relay, acknowledgements,
opaque cursors, duplicates, corrections, ordering and clock epochs.

Every suite and receipt declares
``qualification_boundary=documented_architecture_and_replay_only``. Passing
replay does not establish provider approval, account entitlement, background
delivery, raw-sensor access, exact hardware support, physical-device
qualification, clinical performance or safety.

Wire Contracts
--------------

Rust owns the records in ``fluctara-types::edge_sync``. Python mirrors them in
``fluctara.contracts.edge_sync``. The Draft 2020-12 wire schema is
``schemas/fluctara.edge-sync.v1.schema.json``.

``fluctara.edge-sync-suite.v1``
   Complete platform evidence, one versioned edge-node descriptor, and an
   ordered deterministic event stream. Platform rows always set
   ``uniform_raw_access=false`` and ``exact_hardware_qualified=false``.

``fluctara.edge-sync-receipt.v1``
   Hash-bound replay findings, final state, retained record identities, cursor
   digest and aggregate counters. Cursor bodies and biometric payloads are
   never present.

Platform Feasibility
--------------------

The shared fixture records this conservative official-source matrix as of
2026-07-30. ``Conditional`` means that permissions, programmes, runtime
versions, user action, provider approval or a distinct SDK constrain the mode.
It does not mean that the current repository has exercised that path.

.. list-table::
   :header-rows: 1
   :widths: 22 16 16 16 16

   * - Platform family
     - Direct live
     - Platform store
     - Vendor cloud
     - File import
   * - Apple Watch
     - Conditional
     - Documented
     - Unavailable
     - Unavailable
   * - Wear OS
     - Conditional
     - Conditional
     - Unavailable
     - Unavailable
   * - Samsung Health
     - Conditional
     - Conditional
     - Unavailable
     - Unavailable
   * - Garmin
     - Conditional
     - Unavailable
     - Conditional
     - Unavailable
   * - Fitbit (July 2026)
     - Unavailable
     - Unavailable
     - Conditional
     - Unavailable
   * - Oura
     - Unavailable
     - Unavailable
     - Conditional
     - Unavailable
   * - Polar AccessLink
     - Unavailable
     - Unavailable
     - Documented
     - Unavailable

Official Constraints
^^^^^^^^^^^^^^^^^^^^

* Apple documents active workout background execution with constrained CPU,
  per-type HealthKit authorisation, observer notifications that require a
  follow-up query, and incremental anchored queries:
  `workout sessions <https://developer.apple.com/documentation/healthkit/running-workout-sessions>`__,
  `observer queries <https://developer.apple.com/documentation/healthkit/executing-observer-queries>`__,
  and `queries <https://developer.apple.com/documentation/healthkit/queries>`__.
* Wear OS Health Services separates passive, measure and exercise clients.
  Health Connect incremental sync uses change tokens that can expire:
  `Health Services <https://developer.android.com/health-and-fitness/health-services>`__,
  `permissions <https://developer.android.com/health-and-fitness/health-services/permissions>`__,
  and `Health Connect sync <https://developer.android.com/health-and-fitness/health-connect/sync-data>`__.
* Samsung separates its watch Sensor SDK from Samsung Health Data SDK access;
  both have exact runtime/device constraints and do not support emulator
  qualification:
  `Sensor SDK introduction <https://developer.samsung.com/health/sensor/guide/introduction.html>`__,
  `Data SDK overview <https://developer.samsung.com/health/data/overview.html>`__,
  and `data access <https://developer.samsung.com/health/data/guide/features/data-access.html>`__.
* Garmin Connect data arrives after a user syncs to Garmin Connect; direct
  real-time access is a separate Health SDK path:
  `Health API <https://developer.garmin.com/gc-developer-program/enterprise/health-api/>`__
  and `developer programme <https://developer.garmin.com/gc-developer-program/overview/>`__.
* The Fitbit row is historical. `Google closed the Fitbit Web API and
  Fitbit OAuth on 2026-11-02 <https://developers.google.com/health/about>`__.
  The legacy client refuses all requests locally. Google Health API access
  requires fresh Google OAuth consent. See the wellness tracker for the separate server connector.
* For Withings, upload readings to the Withings app first. Use Settings → Integrations → Withings for consent and cloud imports. See the wellness tracker guide.
* For WHOOP, sync the band to WHOOP first. Use Settings → Integrations → WHOOP for consent and cloud imports. See the wellness tracker guide.
* For Oura V2, sync the ring with its app first. Then use Settings → Integrations → Oura to import saved readings into the wellness tracker. See
  `V2 API <https://cloud.ouraring.com/v2/docs>`__ and
  `authentication <https://cloud.ouraring.com/docs/authentication>`__.
* For Polar, link the account in Settings → Integrations → Polar before uploading exercises to Flow. The tracker imports selected sleep and exercise records through the `AccessLink API <https://www.polar.com/accesslink-api/>`__ (v3). Direct H10 and Verity Sense streams use separate Web Bluetooth paths.

Edge State and Recovery
-----------------------

The replay node begins without permissions and disconnected. It reaches
``ready`` only when all declared permissions are granted, transport is
connected and no records await acknowledgement.

Records remain digest-only and ``simulated=true``. Stable
``stream_id``/``source_record_id`` identity makes exact duplicates idempotent.
Corrections must increment revisions and name the immediately prior revision.
Ticks and sequence numbers cannot regress inside a source epoch; an explicit
new epoch permits a reset without inventing continuity.

Offline records remain in a bounded insertion-ordered buffer. Relay does not
delete them. Only an acknowledgement naming records currently in that buffer
may remove them. Expired cursors require reset and bounded reread with the same
deduplication rules. Retention expiry is explicit and counted.

Running Replay
--------------

.. code-block:: bash

   fluctara edge-sync \
     --fixture tests/fixtures/edge_sync_suite_v1.json \
     --output edge-sync-receipt.json

``--json`` prints canonical receipt JSON. The command exits non-zero for a
malformed suite or when an observed outcome differs from the fixture
expectation.

Python API
----------

Use ``fluctara.contracts.edge_sync`` to parse, canonicalise and validate the
wire records. Use ``fluctara.devices.edge_sync.run_edge_sync_suite`` to execute
replay and ``fluctara.devices.edge_sync.verify_edge_sync_receipt`` to
authenticate a receipt.

For authenticated protocol custody, local compilation, encrypted derived-event
queues and purpose-bound selective disclosure, see :doc:`edge_runtime`. That
runtime does not change this page's provider and physical-hardware evidence
boundary.
