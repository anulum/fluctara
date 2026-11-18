.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — One-Time Commerce API Documentation

One-Time Commerce
=================

The one-time commerce domain records local orders, payment attempts,
entitlements, gifts, refunds, disputes, and bounded download grants. It is a
provider-independent prerequisite for checkout. The separate
:doc:`commerce-checkout` boundary can bind it to Polar's isolated sandbox. This
domain itself does not call a payment provider, create a product or price,
accept a live webhook, deliver an asset, or publish a purchase action.

Configuration
-------------

``FLUCTARA_COMMERCE_OWNER_ID`` identifies the single programme-catalogue owner
whose active local SKUs may be ordered. Blank configuration disables every
route with ``503``. ``FLUCTARA_COMMERCE_TOKEN_SECRET`` must contain at least 32
bytes and is dedicated to replay-stable guest, gift, and download-grant token
derivation. It is intentionally independent of authentication keys so an auth
rotation does not strand paid access.

When a commerce route cannot run for a reason only the operator can fix — a
missing merchant id or token custody key, an invalid product mapping, a
provider fault, or delivery storage that is unconfigured or unreadable — it
answers ``503`` with one fixed sentence and logs the cause on the server:
``Purchases are temporarily unavailable. Please try again later.`` (merchant or
custody settings), ``Checkout is temporarily unavailable. Please try again
later.`` (checkout provider or product mapping) and ``Purchase delivery is
temporarily unavailable. Please try again later.`` (delivery storage or
access). Refusals a caller can act on — unknown order, conflicting state,
expired access, invalid byte range, changed purchase terms — keep their own
text and status.

Order and Payment State
-----------------------

An order snapshots one exact local SKU, programme version, currency, and
integer minor-unit amount. Later catalogue edits cannot rewrite those terms.
Withdrawn SKUs are rejected. Only active versions with a source-master or
encoded-variant deliverable are orderable; artwork alone is insufficient.

Payment attempts are provider-neutral. The operator boundary may append
``pending``, ``authorised``, ``captured``, ``failed``, ``cancelled``,
``disputed``, or ``refunded`` events after a provider adapter verifies them.
Provider sequence numbers are monotonic. Duplicate event IDs replay the
durable result; a distinct older sequence is retained as an ignored audit event
and cannot regress state.

Secure asset delivery is a separate boundary documented in
:doc:`commerce-delivery`. It turns an active entitlement and bounded grant into
a short-lived account-bound ticket, verifies immutable bytes, supports range
recovery, and provides provider-independent purchase export. It never treats a
bearer link or offline snapshot as current entitlement proof.

Capture creates at most one entitlement per order. A refund changes the
entitlement to ``refunded`` and revokes live grants. A dispute suspends access
and revokes live grants; a later captured resolution may reactivate access
unless an operator manually revoked it. Manual revocation is terminal for
access and affects only the one-time entitlement. The contract states
``access_source=one_time_purchase`` and
``coexists_with_subscription=true``; no operation reads, rewrites, or revokes a
subscription.

Guest and Gift Binding
----------------------

Guest orders have no account owner until an authenticated account presents the
one-time claim token. Gift orders retain the purchaser and bind a captured
entitlement to one recipient; pre-capture gift claims fail without consuming
the token. Claim tokens are derived with keyed HMAC and only their
SHA-256 digests are stored. Claim succeeds once, uses constant-time digest
comparison, and returns ``404`` for missing, foreign, consumed, or incorrect
claims so it does not expose an ownership oracle. Guest gifts are rejected in
version 1 to avoid ambiguous dual-claim custody.

Download-Grant Boundary
-----------------------

An active entitlement may issue a grant for an ascending exact set of at most
32 assets that belong to the purchased programme version. Expiry must be in the
future and no more than seven days away; use count is limited to eight. The
bearer secret is returned at issuance and only its SHA-256 digest is stored.
Idempotent replay derives the same secret from the dedicated key without
persisting plaintext.

Redemption is account-scoped, increments the bounded use count, and returns
only authorised asset identifiers. It returns no bytes, object key, filesystem
path, signed URL, or storage location. Secure range/resume delivery and offline
custody remain the separate secure-delivery boundary.

Persistence and Audit
---------------------

Six normalized tables store current orders, attempts, entitlements, grants,
append-only events, and durable command replay. Every mutation appends a
per-order predecessor-linked SHA-256 event. The migration is reversible and
follows the programme-catalogue head. SQLite restart recovery is covered by
focused tests.

HTTP API
--------

Authenticated account routes:

* ``POST /api/v1/orders``
* ``GET /api/v1/orders``
* ``GET /api/v1/orders/{order_id}``
* ``POST /api/v1/orders/claim``
* ``POST /api/v1/orders/grants``
* ``POST /api/v1/orders/grants/redeem``

Operator-only routes:

* ``POST /api/v1/orders/guest``
* ``POST /api/v1/orders/{order_id}/payment-attempts``
* ``POST /api/v1/orders/{order_id}/payment-attempts/{attempt_id}/events``
* ``POST /api/v1/orders/entitlements/{entitlement_id}/revoke``

Python API
----------

.. automodule:: fluctara.contracts.commerce
   :members:

.. automodule:: fluctara.commerce.store
   :members:

.. automodule:: fluctara.commerce.grants
   :members:

.. automodule:: fluctara.commerce.persistence
   :members:

.. automodule:: fluctara.api.v1.orders
   :members:
