.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Operational Observability and Reconciliation

Operational observability and reconciliation
=============================================

This runbook governs Fluctara's local operational control plane. It accepts a
closed, privacy-minimised vocabulary; stores durable observations, alerts and
page-outbox state; reconciles digest-only projections; and builds the dashboard
from those SQL records. It does not configure a production collector, telemetry
processor, pager provider, on-call rota, stop-sale control or download-disable
control. Those mutations require separate owner and privacy approval.

Disabled-by-default boundary
----------------------------

The operator routes are unavailable unless all of the following are configured:

.. code-block:: bash

   FLUCTARA_OPERATIONS_ENABLED=true
   FLUCTARA_OPERATIONS_OWNER_ID=<bounded-operational-owner>
   FLUCTARA_OPERATIONS_RETENTION_DAYS=30
   FLUCTARA_OPERATOR_USERS=<authorised-user-list>

Retention must be between 1 and 365 days. API access requires an authenticated
user listed in ``FLUCTARA_OPERATOR_USERS``. The owner is server configuration,
not caller input, so one request cannot select a different operational tenant.
The API is mounted below ``/api/v1/operations`` and offers observation append,
alert list/resolve, complete-domain reconciliation, dashboard and bounded
retention operations.

Privacy contract
----------------

Observations accept only a bounded domain, signal, severity and outcome; an
idempotency key; optional aggregate value/unit; an absolute event time; and
SHA-256 correlation/trace digests. Extra fields are rejected. Raw user, device,
order, entitlement, payload, URL, log-message and trace bodies have no contract
field and must never be transformed into metric labels.

The domains are compiler, delivery, device quality, commerce, entitlement,
download, evidence, correction, safety, queue, webhook and drift. Prometheus is
only a low-cardinality projection of a successfully committed observation. It
labels signal counts by domain/signal/outcome and newly opened alerts by
domain/severity. Idempotent replays and later occurrences of an existing
incident do not increment the opened-alert counter.

SLO and incident rules
----------------------

Critical severity, failed outcome and stopped outcome always open an incident.
The following aggregate thresholds also open one:

.. list-table::
   :header-rows: 1

   * - Signal/unit
     - Healthy boundary
     - Alert condition
   * - lag / milliseconds
     - at most 300,000
     - greater than 300,000
   * - backlog / count
     - zero
     - greater than zero
   * - drift / ratio
     - at most 0.01
     - greater than 0.01
   * - quality / ratio
     - at least 0.95
     - less than 0.95

An incident identity is the digest of owner, domain, signal and the supplied
correlation digest. Repeated observations increase its occurrence count but
create one alert and one pending local page row. Resolution acknowledges that
row atomically. Reusing a resolved incident correlation fails closed: the
producer must issue a fresh correlation digest for a genuinely new incident.
This prevents a resolved page from silently suppressing a later fault.

Producer instrumentation
------------------------

Each producer owns its idempotency key and correlation lifetime. It must emit an
absolute ``occurred_at`` time, rotate correlation for a new incident and reuse
the exact request for transport retry. A key reused with different content is a
conflict. Emit aggregate counts, ratios and durations only; retain detailed
diagnostic material in its separately governed source system.

Instrument the named boundaries rather than arbitrary log lines: compiler and
delivery completion/failure, device quality, checkout/webhook and entitlement,
download completion/failure, evidence lag, correction, safety stop, queue
backlog and projection drift. An observation is authoritative only after its SQL
commit. Prometheus is not a replacement event ledger.

Reconciliation
--------------

``POST /api/v1/operations/reconcile`` replaces the complete projection for every
domain listed in ``replace_domains``. Facts contain only a domain, key digest,
state digest, count and absolute source time. Domain names and domain/key
identities must be unique, and every fact must belong to a replaced domain.

The reconciler inserts missing facts, repairs changed facts, removes ghost facts
absent from the complete snapshot and records one durable replay receipt. Reusing
an idempotency key with different content is rejected. Replaying the exact
request returns the exact prior result. Callers must never send a partial snapshot
while declaring its domain complete.

Triage and recovery
-------------------

1. Confirm the operator route is intentionally enabled and the configured owner
   is correct. Do not bypass a disabled or unconfigured response.
2. Read ``/dashboard`` and ``/alerts``. Compare the affected domain's durable
   observation/failure, open-alert, pending-page and projection counts with the
   authoritative producer.
3. Contain the source fault under its own runbook. A local page is evidence, not
   authority to mutate production sale, download, device or safety controls.
4. Supply a complete digest-only snapshot to ``/reconcile``. Retry with the same
   idempotency key only when its bytes are identical.
5. Confirm a second exact reconciliation is unchanged, then resolve the alert.
   If the alert has no page row or a commit fails, keep the incident open and
   treat the control plane as unhealthy.
6. Use ``/retention`` in bounded batches. Expired observations, resolved
   alert/page pairs and old reconciliation receipts are eligible. Open alerts,
   pending pages and current projections are retained.

Qualification
-------------

Local qualification injects database write failures, lag/quality breaches and
duplicate delivery; proves one-page deduplication, resolution rollback, owner
isolation, contract privacy, complete-domain drift repair, dashboard-to-SQL
parity, migration round trips and bounded retention. The CI qualification also
runs two independent processes against PostgreSQL, observes both writers inside
the real database insert path and proves exact-request replay and changed-request
conflict handling for observations and reconciliations. Combined line and branch
coverage across the operational API, contracts, persistence and metric surfaces
must remain at least 99 percent; tests exercise public production surfaces and
real database failure boundaries rather than mock-only coverage paths. This is
implementation evidence only. A production canary, external pager/on-call
delivery, stop-sale or download-disable game day remains separately authorised
release work.
