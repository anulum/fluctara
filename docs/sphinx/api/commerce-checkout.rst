.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Commerce Checkout API Documentation

Commerce Checkout and Fulfilment
=================================

The one-time checkout boundary creates Polar checkout sessions in the single
deployment-selected environment for
existing account-bound orders. It never creates or edits a provider product or
price. Provider access tokens remain server-side. The adapter accepts only the
exact API and checkout-host pair defined for ``sandbox`` or ``production`` and
refuses non-HTTPS return URLs.

Checkout is not entitlement authority. The browser redirect and the
informational checkout-status route can only report ``open``, ``succeeded``,
``expired``, or ``failed``. Only a verified ``order.paid`` webhook whose local
order, payment attempt, provider checkout, product, currency, and immutable
minor-unit total all match can capture payment and create an entitlement.
Polar's ``confirmed`` checkout status is deliberately not treated as payment.

Configuration
-------------

The following environment variables are required in addition to the one-time
commerce owner and token key:

``FLUCTARA_COMMERCE_POLAR_ACCESS_TOKEN``
   Server-only Organization Access Token created in the selected Polar environment.

``FLUCTARA_COMMERCE_POLAR_WEBHOOK_SECRET``
   Matching endpoint secret used by the reference ``standardwebhooks`` verifier.

``FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON``
   Non-empty JSON object mapping local SKU IDs to pre-existing Polar
   product IDs. No product or price mutation is performed.

``FLUCTARA_COMMERCE_CHECKOUT_SUCCESS_URL``
   Fixed HTTPS informational redirect. The default,
   ``https://api.fluctara.com/api/v1/public-purchases/confirmation?checkout_id={CHECKOUT_ID}``,
   is the server's own confirmation page and includes Polar's
   ``{CHECKOUT_ID}`` placeholder. Loading this URL cannot grant access.

``FLUCTARA_COMMERCE_CHECKOUT_RETURN_URL``
   Fixed HTTPS return URL displayed when checkout is cancelled. The default
   is the website's programme list, ``https://fluctara.com/programmes/``.

HTTP API
--------

Authenticated account routes:

* ``POST /api/v1/order-checkout/{order_id}`` creates or idempotently replays a
  checkout for an order owned by the caller.
* ``GET /api/v1/order-checkout/{checkout_id}`` returns only the caller's bounded
  checkout projection.

Provider route:

* ``POST /api/v1/order-checkout/webhooks/polar`` verifies the exact raw body
  and standard-webhooks headers before parsing or journaling the event.

Operator routes:

* ``GET /api/v1/order-checkout/operations/events`` lists PII-minimised journal
  projections, never raw payloads, customer fields, secrets, or signed URLs.
* ``POST /api/v1/order-checkout/operations/recover`` finishes interrupted
  deliveries, retries due ones and reconciles dead letters from the selected environment's Orders API.

Withdrawal from a Contract
--------------------------

``GET /api/v1/public-purchases/withdraw`` serves a form for consumers who
withdraw from a purchase or a membership. It needs no account, and the footer
of every website page and of every purchase page links to it as "Withdraw from
contract here". The form asks for the name, the contract and an address for
the confirmation; its button is "Confirm withdrawal".

``POST /api/v1/public-purchases/withdraw`` takes the URL-encoded form and does
three things:

1. It stores the statement in ``commerce_withdrawals``: encrypted with the
   commerce key, found again by a keyed digest of the address, with its number
   and the time at which it arrived.
2. It queues the confirmation ``purchase.withdrawal_receipt`` to the consumer,
   with the content of the statement, the date and the time.
3. It queues the notice ``purchase.withdrawal_notice`` to
   ``FLUCTARA_MAIL_SUPPORT``, with the purchases stored for this address:
   order, state, payment and first download, by the link of the purchase or
   through an account. It also says whether a confirmation went out.

The same statement sent again within 24 hours keeps its number and time and
sends no further message. Every statement is stored and reported to the support
address. Only the confirmations are limited, because a stranger can enter
somebody else's address: an address gets at most five in 24 hours, in any
letter case. After that the page still gives the number, and the notice asks to
confirm the statement by hand. When the shop key is missing or the messages cannot be queued, the page answers
``503``, says that nothing was confirmed and names the same address. A message
by email counts just the same.

The server neither refunds a payment nor ends access by itself, because
anybody can type any address into the form. A person decides:

* The right exists for fourteen days from the purchase and only while no file
  was downloaded. The notice states both times.
* Refund a valid withdrawal in full at Polar within fourteen days of the time
  in the notice. The refund event then ends access to the files.
* Answer the consumer in every case.

The access message of a purchase confirms what the buyer accepted: immediate
delivery, the end of the right to withdraw with the first download, and the
version of the terms of sale.

Event and Receipt Custody
-------------------------

Supported provider events are ``order.created``, ``order.paid``, and
``order.refunded``. ``order.created`` is retained as an ignored journal fact
because an order can exist before payment. Paid/refunded events retain a
minimised projection containing provider IDs, Fluctara order/attempt metadata,
event time, paid flag, invoice number, currency, subtotal, tax, total, refund
amount, and receipt-availability flag. Customer name, email, address, tax ID,
payment details, raw request bytes, provider token, webhook secret, client
secret, receipt PDF, and presigned receipt URL are not persisted.

``order.refunded`` carries the cumulative refunded amount. When it equals the
order total, the payment and order become ``refunded`` and access ends. When it
is smaller, the refund is recorded and processed: the order's audit chain gains
``payment.partial_refund`` (reason ``provider.order_partially_refunded``) under
the provider's event ID, the journal row keeps the amount, and the order,
payment attempt and entitlement stay as they are, because only a full
refund ends access. A refund of zero or above the total,
or one for an order that was never captured, is refused and retried like any
other inconsistent event. Until 2026-11-25 every partial refund was refused
and, after five retries, dead-lettered.

The raw-body SHA-256 digest binds each journal row to its delivery. Reusing one
provider event ID with different bytes fails with ``409``. Duplicate identical
deliveries return the prior journal state and never create a second
entitlement.

Failures enter bounded exponential retry, which the server works off by itself.
Five failed applications become a dead letter, whose attempts go on with pauses
of up to one day. The server and the operator recovery route use Polar's order
read API to reconcile dead letters. When it gives no usable answer, the stored
message is applied. See :doc:`../operations/commerce-fulfilment` for the
operational procedure.

If Polar creates a checkout but the process stops before its local checkout row
commits, a later signed event may rebuild that binding only when its local order
and payment attempt already exist, the order is account-bound, and the provider
product still exactly matches the configured SKU mapping. This closes the
provider-success/local-commit crash window without trusting a browser redirect.

Python API
----------

.. automodule:: fluctara.contracts.checkout
   :members:

.. automodule:: fluctara.commerce.provider
   :members:

.. automodule:: fluctara.commerce.fulfilment
   :members:

.. automodule:: fluctara.commerce.order_turns
   :members:

.. automodule:: fluctara.commerce.recovery_worker
   :members:

.. automodule:: fluctara.api.v1.order_checkout
   :members:
