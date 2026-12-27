.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Secure Commerce Delivery API Documentation

Secure Commerce Delivery
========================

The paid-asset boundary extends an active account entitlement and its bounded
download grant into a fifteen-minute delivery ticket. The bearer token is
returned once and only its SHA-256 digest is stored. Every byte request still
requires the authenticated account, exact merchant, delivery identity, and
token. Foreign objects share the same ``404`` result.

A purchase made on the public pages keeps its ninety days of access when it is
claimed into an account. After them, listing, tickets and downloads answer
``410``.

Assets are resolved only from an immutable catalogue passport. The configured
custody file must have the catalogue byte length and SHA-256 digest before a
ticket is issued and again before bytes are streamed. Paths are derived from
the digest, never from caller input.

HTTP API
--------

* ``GET /api/v1/order-delivery/entitlements/{entitlement_id}/assets`` lists
  immutable asset passports for one active caller-owned entitlement.
* ``POST /api/v1/order-delivery/tickets`` consumes a bounded one-use grant and
  returns one short-lived account-bound ticket.
* ``GET /api/v1/order-delivery/{delivery_id}`` requires the
  ``X-Fluctara-Delivery-Token`` header and supports one HTTP ``Range`` interval.
* ``GET /api/v1/order-delivery/export`` returns provider-independent orders,
  entitlements, event history, and asset passports with a canonical digest.

The server refuses multiple or invalid ranges with ``416``. A completed range
cannot be requested again under the same ticket. Up to 64 range requests are
allowed, after which the ticket is revoked. Contiguous completed intervals are
merged; covering the entire asset completes the ticket and subsequent replay
returns ``410``. A client recovering from an interruption obtains a new ticket
and resumes from its locally verified prefix.

Offline custody
---------------

The product app verifies the complete SHA-256 before encryption. It derives a
non-extractable AES-GCM key from a user-held passphrase with PBKDF2-SHA-256 and
stores only ciphertext, salt, IV, immutable passport, and last-verified
entitlement time in IndexedDB. Offline data is explicitly a last-verified
snapshot, not proof of current entitlement. The system does not claim that
browser storage can enforce deletion after a refund; reconnecting refreshes
current state while legitimate export and recovery remain available.

Python API
----------

.. automodule:: fluctara.contracts.commerce_delivery
   :members:

.. automodule:: fluctara.commerce.delivery
   :members:

.. automodule:: fluctara.api.v1.order_delivery
   :members:
