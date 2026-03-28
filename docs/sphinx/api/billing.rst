Billing & Subscriptions
========================

**Module:** ``src/fluctara/api/v1/billing.py``
**Engine:** ``src/fluctara/billing/engine.py``
**Prefix:** ``/api/v1/billing``

The billing API manages subscription checkout, lifecycle, invoices, and
Stripe webhook integration. Operates in two modes:

- **Demo mode** (default): no Stripe SDK required. Checkout sessions
  return local URLs and can be completed via the ``complete`` endpoint.
  Suitable for development and testing.
- **Live mode**: activated when ``STRIPE_SECRET_KEY`` environment
  variable is set. Checkout sessions redirect to Stripe-hosted payment
  pages.

Tiers & Pricing
---------------

Billing integrates with the membership tier system:

.. list-table::
   :header-rows: 1
   :widths: 15 15 15 55

   * - Tier
     - Monthly
     - Yearly
     - Features unlocked
   * - ``FREE``
     - $0
     - $0
     - 3 sessions/week, basic protocols, 7-day history
   * - ``PREMIUM``
     - $9.99
     - $99.99
     - Unlimited sessions, all protocols, 3 devices, analytics
   * - ``PRO``
     - $19.99
     - $199.99
     - Unlimited devices, clinical protocols, SCPN bridge, FHIR export
   * - ``ENTERPRISE``
     - Custom
     - Custom
     - White-label SDK, HIPAA compliance, multi-tenant

Checkout
--------

.. list-table::
   :header-rows: 1
   :widths: 10 30 20 40

   * - Method
     - Path
     - Request Model
     - Description
   * - POST
     - ``/checkout/session``
     - ``CheckoutRequest``
     - Create a checkout session. In demo mode, returns a local URL.
       In live mode, returns a Stripe checkout URL for redirect.
   * - POST
     - ``/checkout/complete/{session_id}``
     - ---
     - Complete a demo checkout session. Creates the subscription and
       first invoice. Returns 400 if the session is invalid or already
       completed. Not used in live mode (Stripe webhooks handle this).

**CheckoutRequest:**

.. code-block:: json

   {
     "user_id": "usr_abc123",
     "tier": "PREMIUM",
     "interval": "monthly",
     "success_url": "https://fluctara.com/app/billing?success=true",
     "cancel_url": "https://fluctara.com/app/billing?canceled=true"
   }

``tier`` must be ``PREMIUM``, ``PRO``, or ``ENTERPRISE``.
``interval`` must be ``monthly`` or ``yearly``.

**Response:**

.. code-block:: json

   {
     "session_id": "abc123def456",
     "url": "/billing/success?session_id=abc123def456&tier=PREMIUM&demo=true",
     "amount_cents": 999,
     "tier": "PREMIUM",
     "interval": "monthly"
   }

In live mode, ``url`` is a ``https://checkout.stripe.com/...`` URL.

Subscriptions
-------------

.. list-table::
   :header-rows: 1
   :widths: 10 30 20 40

   * - Method
     - Path
     - Request Model
     - Description
   * - GET
     - ``/subscription/{user_id}``
     - ---
     - Retrieve the active subscription for a user. Returns
       ``{"tier": "FREE", "status": "none"}`` if no subscription.
   * - POST
     - ``/subscription/cancel``
     - ``CancelRequest``
     - Cancel an active subscription. Returns ``{"ok": true}`` on
       success, ``{"ok": false}`` if no active subscription found.
   * - GET
     - ``/tier/{user_id}``
     - ---
     - Quick tier check. Returns ``{"tier": "PREMIUM"}`` for the
       user's effective tier (``FREE`` if no active subscription).

**CancelRequest:**

.. code-block:: json

   {
     "user_id": "usr_abc123"
   }

Invoices
--------

.. list-table::
   :header-rows: 1
   :widths: 10 30 20 40

   * - Method
     - Path
     - Request Model
     - Description
   * - GET
     - ``/invoices/{user_id}``
     - ---
     - List invoices for a user. Accepts optional ``limit`` query
       parameter (default 20). Returns most recent first.

**Response:**

.. code-block:: json

   {
     "invoices": [
       {
         "invoice_id": "inv_abc123",
         "user_id": "usr_abc123",
         "subscription_id": "sub_abc123",
         "amount_cents": 999,
         "currency": "usd",
         "status": "paid",
         "period_start": "2026-03-01T00:00:00+00:00",
         "period_end": "2026-04-01T00:00:00+00:00",
         "created_at": "2026-03-01T00:00:00+00:00"
       }
     ]
   }

Webhooks
--------

.. list-table::
   :header-rows: 1
   :widths: 10 30 20 40

   * - Method
     - Path
     - Request Model
     - Description
   * - POST
     - ``/webhook``
     - Stripe event JSON
     - Handle Stripe webhook events. Supports
       ``checkout.session.completed``,
       ``customer.subscription.deleted``, and ``invoice.paid``.

Configure this URL in the Stripe Dashboard under Webhooks:
``https://api.fluctara.com/api/v1/billing/webhook``

Handled events:

- ``checkout.session.completed`` — Creates subscription from checkout
  session metadata (``fluctara_session_id``).
- ``customer.subscription.deleted`` — Cancels the matching subscription
  using user ID from metadata.
- ``invoice.paid`` — Acknowledged (no-op in current implementation).
- All other events — Ignored with ``{"action": "ignored"}``.

Mode Detection
--------------

.. list-table::
   :header-rows: 1
   :widths: 10 30 20 40

   * - Method
     - Path
     - Request Model
     - Description
   * - GET
     - ``/mode``
     - ---
     - Returns ``{"live": true, "mode": "live"}`` or
       ``{"live": false, "mode": "demo"}``. Determined by whether
       ``STRIPE_SECRET_KEY`` is set.

Environment Variables
---------------------

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Variable
     - Description
   * - ``STRIPE_SECRET_KEY``
     - Stripe secret key (``sk_live_...`` or ``sk_test_...``). When set,
       enables live mode with real Stripe checkout. When unset, billing
       operates in demo mode.
