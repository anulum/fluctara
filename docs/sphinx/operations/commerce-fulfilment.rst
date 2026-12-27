.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Commerce Fulfilment Runbook

Commerce Fulfilment Recovery Runbook
=====================================

This procedure is for Polar sandbox qualification. It does not authorise live
provider configuration, product/price creation, charges, deployment, or public
checkout activation.

Detection
---------

Query ``GET /api/v1/order-checkout/operations/events`` with an operator token.
Investigate any ``retry`` or ``dead_letter`` row, and a ``received`` row older
than five minutes: its processing was interrupted. Use the event ID, order ID,
attempt ID, payload digest, retry count, bounded error, and timestamps for
correlation. Never request or copy a provider token, webhook secret, raw payload,
customer PII, payment details, or receipt URL into an incident record.

Recovery without an operator
----------------------------

The server looks at the journal once a minute
(``FLUCTARA_COMMERCE_RECOVERY_SECONDS``, at least 1) and takes up to 20 due
messages. Of several server processes on one database, one does the round. A
message that keeps failing becomes a ``dead_letter`` after five attempts. The
pauses between its attempts then double up to one day, and after 100 attempts
only the recovery endpoint takes it. ``next_retry_at`` in the journal names the
next attempt. For a dead letter the server first asks Polar for the present
state of the order. When Polar gives no usable answer, the stored message is
applied, because its signature was checked. A stop of the server finishes the
message in hand and leaves the rest for the next start.

``GET /ready`` reports ``workers`` as ``unavailable`` while the rounds cannot
reach the database. A missing setting of the shop does not affect it: the
messages stay in the journal and the log names the setting.

Recovery by an operator
-----------------------

1. Confirm the referenced local order and checkout belong to the configured
   merchant and that the local SKU still maps to the same pre-existing sandbox
   product.
2. Confirm Polar sandbox service health and the webhook endpoint configuration
   outside application logs. Do not print secrets.
3. Call ``POST /api/v1/order-checkout/operations/recover`` with a limit between
   1 and 200. It does the same work at once and does not wait for the next
   attempt of a dead letter. An interrupted delivery also finishes when Polar
   sends the event again.
4. Re-query the journal. ``processed`` means the required state transition was
   reached; ``ignored`` is expected for ``order.created``. A remaining
   ``dead_letter`` requires inspection of immutable terms or provider metadata.
5. Verify the account's ``GET /api/v1/orders/{order_id}`` response. Entitlement
   must exist only after a matching paid event, and it must be refunded after a
   matching full-refund event.

Failure classes
---------------

``Invalid provider webhook``
   Signature, timestamp, JSON shape, supported-event vocabulary, or required
   metadata failed before journal insertion. Responding with ``400`` is correct.

``provider event metadata does not match checkout custody``
   Treat as a security event. Do not rewrite local IDs to accommodate it.

``provider currency/total does not match immutable order terms``
   Keep access closed. Reconcile the sandbox product mapping and local SKU;
   never adjust the already-created order snapshot.

``payment transition pending->refunded is not allowed`` or ``captured order entitlement is missing``
   A full or a partial refund arrived before its payment and was retained for
   retry. The payment of the same order applies it when it arrives.

``provider event did not reach its required state``
   A stale event was retained for retry. It reaches dead-letter custody after its
   fifth attempt.

Several server processes
------------------------

Payment messages, claims, revocations and download grants of one order take
turns, also between server processes that share the database. So do two requests
for one checkout. A process that ends gives its turn back. PostgreSQL holds the
turns as advisory locks. Beside a SQLite database lie up to 64 empty files whose
names end in ``.order-00.lock`` to ``.order-63.lock``, and one that ends in
``.commerce-recovery.lock``. They must stay on a local POSIX filesystem and must
never be removed or replaced while a server process uses the database.

Rollback and provider outage
----------------------------

Disable checkout creation by removing the sandbox product mapping or sandbox
token from the protected service environment and restart the service. Existing
orders, checkouts, journal rows, and entitlements remain in the main database.
The order API continues to expose already-earned access. Never delete journal
rows as an outage response. Restore the database and protected configuration,
run ``alembic upgrade head``, then use the recovery endpoint to reconcile.
