<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Billing and subscriptions
-->

# Billing & Subscriptions

**Module:** `src/fluctara/api/v1/billing.py` **Module:** `src/fluctara/billing/subscriptions.py` **Prefix:** `/api/v1/billing`

The billing API manages subscription checkout, lifecycle, invoices, durable granted-access entitlements, and provider webhook integration. Checkout sessions, local subscriptions, invoices, grants, and webhook event ledgers are stored in the SQLite database selected by `FLUCTARA_BILLING_DB_PATH`. For real account rows, checkout creation, local subscription activation, successful cancellation, and verified payment-failure webhooks also queue mandatory `billing.checkout_created`, `billing.subscription_active`, `billing.subscription_cancelled` (access continues to the period end), `billing.subscription_resumed` (a cancellation was withdrawn), `billing.subscription_ended` (paid access has ended), `billing.invoice_available`, and `billing.payment_failed` notices in the durable mail outbox selected by `FLUCTARA_MAIL_DB_PATH`. Delivery remains sink-safe unless the separate mail transport readiness gates enable real sending.

It operates in three modes:

- **Demo mode** (default): no Stripe SDK required. Checkout sessions return local URLs and can be completed via the `complete` endpoint. Suitable for development and testing.
- **Polar mode**: activated when `POLAR_ACCESS_TOKEN` and product IDs are configured. Checkout sessions are created by Polar and subscription reads are reconciled from Polar customer state.
- **Stripe mode**: legacy fallback when `STRIPE_SECRET_KEY` is configured without Polar product settings. New checkouts are refused with `503` until this provider is qualified. Existing subscriptions can still be cancelled, which needs Stripe's client (`pip install -e ".[billing]"` in the source folder), and webhooks require a verified `Stripe-Signature` header.

In Polar mode, a successful customer-state read with no recognised active subscription (including an absent customer) does not reactivate a retained local subscription. Only an independent valid access grant may provide rights in that case. Local billing records remain historical evidence and are not deleted. Provider failures remain unavailable rather than being interpreted as Free; effective policy can still honour an independent valid grant. An answer from Polar that names a subscription is reused for 60 seconds instead of being fetched on every request (the provider call times out after 10 seconds); an answer that names none is not cached, so a new or renewed subscription counts at once, and it also forgets an older cached one. When Polar cannot be reached after the 60 seconds, a cached subscription whose current period has not ended is still served, so an outage does not stop a paying account's playback; an account without such an entry stays unavailable, so an outage grants nothing new. A membership that renews keeps its plan for up to one hour after the end of the paid period, because Polar names the next period only after charging for it; a cancelled one ends on time. A verified Polar webhook about the account, or a cancellation made here (also one for which Polar names no subscription), drops its cached answer at once, and a drop that lands while Polar is failing a read keeps that read from serving the older answer. The cache lives in each server process; with several workers, the ones that did not receive the webhook notice the change within the 60 seconds (since 2026-11-25).

When Polar reports `trialing` for a recognised plan, the member can use that
plan until `current_period_end`. The end must include a time zone. If it is
missing or invalid, the tier check returns `503` unless the account has an
independent grant. A trial ends at that instant, with no extra hour for
renewal. An independent grant still applies after the trial ends.

## Operator product grants

The separate `/api/v1/operations/grants` authority manages lifetime product access for an existing **verified** account. It never grants an operator role and does not remove the selected tier's normal limits. Every route requires a current operator session; cookie mutations require the usual CSRF header. The operator cannot change their own grant. The account is selected by its user ID, not a submitted email address.

| Method | Path | Effect |
|---|---|---|
| POST | `/preview` | Validate one `apply` or `revoke` intent and return a state-bound `preview_sha256` without changing rights. |
| POST | `/apply` | Apply that preview with a unique `operation_id` (16–128 URL-safe characters); an exact replay returns its receipt without repeating the mutation. |
| GET | `/actions/{operation_id}` | Read the durable operation receipt and current account-bound grant status. |

For `apply`, send `target_user_id`, `action: "apply"`, a `tier` of `PREMIUM`, `PRO` or `ENTERPRISE`, and a printable 3–200-character `reason`. The grant has no expiry. For `revoke`, use `action: "revoke"`, omit `tier`, and give a reason. Send the same fields plus the preview digest and operation ID to `/apply`. A stale preview or conflicting existing grant returns 409. The response identifies the account and SHA-256 of its canonical email, but never returns the address. `grant_active` is a current readback, not proof of the target's authenticated production session.

Newly applied grants are bound to the exact user ID as well as the verified address; a later account change cannot transfer them by matching the old address. A grant source in `FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS` or `FLUCTARA_BILLING_GRANTED_ACCESS` must be removed before revocation. The revocation tombstone prevents an accidentally restored old configuration from re-seeding access after restart. A deliberate later operator apply can re-grant the same account. A confirmed verified email change still suspends product access and follows the separate independent transfer approval described in [authentication](authentication.md); this API cannot bypass that hold. See the [operator recovery runbook](../operations/product-grants.md) before touching a real account.

## Tiers and pricing

The supported tier identifiers are FREE, PREMIUM, PRO and ENTERPRISE. Effective access comes from current subscription/grant policy and the availability gate for each feature; a tier name alone is not evidence of clinical qualification, regulatory compliance or an integration being available. Use the checkout response and the provider checkout to verify the amount, currency and interval before payment. This API reference does not define a separate price catalogue.

## Checkout

| Method | Path                              | Request Model     | Description                                                                                                                                                                                                                                                                                                                                                              |
|--------|-----------------------------------|-------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/checkout/session`               | `CheckoutRequest` | Create a checkout session. In demo mode, returns a local URL. In Polar or Stripe mode, returns a provider checkout URL for redirect. When the bearer token belongs to a stored user, queues the `billing.checkout_created` outbox notice without storing checkout URLs or provider secrets in mail metadata.                                                             |
| POST   | `/checkout/complete/{session_id}` | ---               | Complete a local checkout session. Creates the subscription and first invoice. Returns 404 if the session is invalid or already completed. Provider live mode should complete through verified webhooks. When the subscription owner resolves to a stored user, queues `billing.subscription_active` without storing checkout URLs or provider secrets in mail metadata. |

**CheckoutRequest:**

``` json
{
  "tier": "PREMIUM",
  "interval": "monthly",
  "success_url": "https://app.fluctara.com/membership?checkout=success",
  "cancel_url": "https://app.fluctara.com/membership?checkout=canceled"
}
```

`tier` must be `PREMIUM` or `PRO`. `interval` must be `monthly` or `yearly`. The account comes from the bearer token. `success_url` and `cancel_url` are optional (at most 2048 characters); when given they must have exactly the scheme and host of `FLUCTARA_APP_BASE_URL` (default `https://app.fluctara.com`), otherwise the request is refused with 422, so a checkout link cannot send the payer to another site. Omitted, the provider returns to the app's membership screen.

**Response:**

``` json
{
  "session_id": "abc123def456",
  "url": "/billing/success?session_id=abc123def456&tier=PREMIUM&demo=true",
  "amount_cents": 999,
  "tier": "PREMIUM",
  "interval": "monthly"
}
```

In live mode, `url` is the provider checkout URL.

An account with a Polar trial or a paid Polar membership gets `409` on a
second checkout. Use `POST /portal` to manage the existing subscription.

## Subscriptions

| Method | Path                   | Request Model | Description                                                                                                                                                                                                                                                                                   |
|--------|------------------------|---------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/subscription`        | ---           | Retrieve the caller's subscription, including a current trial. Returns `{"tier": "FREE", "status": "none"}` if no subscription.                                                                                                                                                             |
| POST   | `/subscription/cancel` | ---           | Schedule cancellation at the end of the current period. Access lasts until then. Returns `{"ok": true}` on success, `{"ok": false}` if no active subscription found. In Polar and Stripe mode the provider schedules the end, and its `subscription.canceled` or `customer.subscription.updated` event queues `billing.subscription_cancelled`. Demo and legacy rows without a Stripe id queue that notice here, for a stored account row and from bounded subscription metadata captured before cancellation. Cancelling again changes nothing. A refused provider request returns 503 and changes nothing. |
| POST   | `/portal`              | ---           | Return `{"url": ...}`, the caller's own page at Polar, where a member can manage a trial or change plans. Polar shows the exact amount before the change is confirmed, and the new plan replaces the present one. The address lives briefly and is sent with `Cache-Control: private, no-store`. Returns 404 when Polar is not the active provider or does not know the account, 503 when it cannot be asked. |
| GET    | `/tier`                | ---           | Quick tier check. Returns `{"tier": "PREMIUM"}` for the caller's effective tier (`FREE` if no subscription or grant applies).                                                                                                                                                                           |

Checkout, subscription, cancellation and tier routes answer `503` with a fixed sentence when the payment provider or its configuration fails, and the provider's diagnostic goes to the server log: `Checkout is temporarily unavailable. Please try again later.` for a new checkout and `Membership details are temporarily unavailable. Please try again later.` for the subscription, its cancellation and the tier. Completing a checkout from an account where only the provider confirms payment (live providers, or production) answers `503` with `Membership activates when the payment provider confirms the payment.` Webhook routes keep their own diagnostics for the provider.

## Invoices

| Method | Path        | Request Model | Description                                                                                                     |
|--------|-------------|---------------|-----------------------------------------------------------------------------------------------------------------|
| GET    | `/invoices` | ---           | List invoices for the caller. Accepts optional `limit` query parameter (default 20). Returns most recent first. |

**Response:**

``` json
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
```

## Webhooks

| Method | Path       | Request Model     | Description                                                                                                                                         |
|--------|------------|-------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/webhook` | Provider event JSON | Handle webhook events from the active provider: Polar events signed with Standard Webhooks, or Stripe events signed with `Stripe-Signature`. |

Configure this URL at the provider: `https://api.fluctara.com/api/v1/billing/webhook`

### Polar events

The signature is verified before any field is read. Both Polar secret derivations are accepted: the specification-native `whsec_` secret of current endpoints and the literal secret of endpoints created before Polar's migration. Membership rights are never taken from the event; they are read from the live Polar customer state on each request, so a duplicated, late or out-of-order event cannot grant access. Events drive notices; only a full refund of the running period also ends a subscription:

- `subscription.created`, `subscription.active` — `billing.subscription_active`, once per subscription.
- `subscription.canceled` while the subscription is still active with a future `ends_at` — `billing.subscription_cancelled`, stating access until `ends_at`; keyed by the cancellation time, so a cancellation made again after a withdrawal is announced again.
- `subscription.uncanceled` — `billing.subscription_resumed`, keyed by the modification time.
- `subscription.revoked`, or `subscription.canceled` with status `canceled` or an `ended_at` — `billing.subscription_ended`, once per subscription whatever reports the end.
- `subscription.past_due` — `billing.payment_failed`, keyed by `past_due_at` so failures in different periods each notify.
- `order.paid` — `billing.invoice_available`, once per order.
- `order.refunded` — a full refund (`status` `refunded`) of the order that paid for the running period (`billing_reason` `subscription_create` or `subscription_cycle`) ends the subscription at Polar at once, because Polar returns the money and keeps the subscription. Its own events then announce the end. A partial refund, a refund of an earlier period and a refund of an upgrade keep access. A change from monthly to yearly payment starts a new period, so a full refund of its order (`subscription_update`) ends the subscription too, and a refund of the monthly order before it keeps access. When Polar cannot be reached the route answers `503`, so the event is sent again.
- All other events — acknowledged with `{"action": "ignored"}`.

Each Polar event is audited under its Standard Webhooks message id with the Polar object id beside it, so a redelivery keeps one row and every update of one subscription keeps its own.

### Stripe events

Stripe delivers events at least once and in no guaranteed order, and rights in Stripe mode come from the local subscription row, so that row follows the provider's own sequence. Checkouts are created with `client_reference_id` set to the local checkout id and with the account, tier, interval and checkout id in the metadata of both the session and the subscription it creates.

- `checkout.session.completed` — Completes the checkout named by `client_reference_id` (or `metadata.fluctara_session_id`) and binds the Stripe subscription and customer ids. A subscription state recorded before completion applies at once: a subscription Stripe already ended is stored as ended, grants nothing and is announced with `billing.subscription_ended`; otherwise `billing.subscription_active` is queued.
- `customer.subscription.created`, `customer.subscription.updated`, `customer.subscription.deleted` — Record the subscription object keyed by its Stripe id and ordered by the event's `created` time; an older event, or any non-ended event after the subscription ended, is acknowledged as `ignored_stale` and changes nothing. The billing period is read from `items.data[].current_period_end`. `active`, `trialing` and `past_due` keep access; `cancel_at_period_end` keeps access until the period end and queues `billing.subscription_cancelled` (keyed by `canceled_at`); withdrawing it queues `billing.subscription_resumed`; deletion or a terminal status (`canceled`, `incomplete_expired`, `unpaid`) ends access at `ended_at` at once and queues `billing.subscription_ended`.
- `invoice.paid` — Records the provider event and, when the signed invoice payload contains a stored `metadata.user_id` and usable invoice ID, queues `billing.invoice_available` without storing hosted invoice URLs, payment links, invoice PDFs, or provider customer email copies in mail metadata.
- `invoice.payment_failed` — Records the provider event and, when the signed invoice payload contains a stored `metadata.user_id` and usable invoice ID, queues `billing.payment_failed` without storing hosted invoice URLs, payment links, invoice PDFs, or provider customer email copies in mail metadata.
- All other events — Ignored with `{"action": "ignored"}`.

Every processed Stripe webhook is recorded idempotently in the billing database. Duplicate provider event IDs are kept as one ledger row.

## Export units

A deliverable export consumes one `exports` unit from the account's daily technical allowance (`FREE` 50, `PREMIUM` 100, `PRO` 500, `ENTERPRISE` 1 000), in the same durable 86 400-second window as audio renders. The unit is reserved in the resource ledger before the export runs, settled with the digest of the delivered body when it succeeds, and released when the handler refuses or fails, so a failed export costs nothing. An exhausted allowance answers `429` with `Retry-After` until the window resets; unverifiable rights or storage answer `503` and the export does not run.

Charged exports: `POST /api/v2/research-export/export`, `POST /api/v2/cgm-report/generate-from-data` and `POST /api/v1/cgm/export/csv`. The reporting routes (`POST /api/v1/reporting/reports`, `POST /api/v3/reporting/reports`, `POST /api/v3/reporting/schedules/{schedule_id}/run`) charged a unit until 2026-09-16; they record a request and compile no document, so they are free.

Never charged: a data subject's own personal-data exports (`GET /api/v1/data/export`, `GET /api/v3/data/export`, `/api/v1/profiles/export`) and every read, listing, schedule or submission route. Exports carry no idempotency key, so an uncertain retry of a successful export is a second export.

## Mode Detection

| Method | Path    | Request Model | Description                                                                                                                                    |
|--------|---------|---------------|------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/mode` | ---           | Returns live/demo status, provider name, and whether granted access is enabled. Live mode is true when Polar or Stripe credentials are active. |

## Offline listening leases

Members with Premium, Pro or Enterprise access, including trials, can ask
`POST /api/v1/membership/listening/offline-lease` for a lease that lets the app start a local plan while the device is
offline. The answer carries `payload_base64url` (the signed UTF-8 JSON: `schema_version`
`fluctara.offline-listening-lease.v1`, `lease_id`, `account_sha256`, `tier`, `max_duration_s`, `issued_at`,
`expires_at`, `key_id`), `signature_base64url` (Ed25519 over exactly those bytes) and `key_id`. A client verifies the
signature with a key from `GET /api/v1/membership/listening/offline-keys`, then reads the fields from the signed bytes.
The account appears only as `sha256("fluctara.offline-account.v1:" + account id)`. A lease lasts at most 24 hours and
never beyond the access expiry returned by the listening policy.

Refusals are fixed sentences: 403 `Current membership plan does not include offline session leases.` for Free, 409
`The membership period ends before an offline lease could start.`, and 503 `Offline lease signing is currently
unavailable.` when no valid signing key is configured (`offline-keys` answers 503 for a malformed configuration and an
empty list when no key is set).

## Environment Variables

| Variable                                                         | Description                                                                                                                          |
|------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------|
| `STRIPE_SECRET_KEY`                                              | Stripe secret key (`sk_live_...` or `sk_test_...`). When set, enables Stripe checkout when Polar is not configured.                  |
| `STRIPE_WEBHOOK_SECRET`                                          | Required for the unauthenticated Stripe webhook endpoint. Requests without a valid `Stripe-Signature` fail closed.                   |
| `POLAR_ACCESS_TOKEN` | Enables Polar checkout when matching product IDs are configured. The token needs the scopes `checkouts:write`, `customers:read`, `customer_sessions:write` and `subscriptions:write`. |
| `POLAR_PRODUCT_PREMIUM_MONTHLY` / `POLAR_PRODUCT_PREMIUM_YEARLY` | Polar product IDs for Premium monthly and yearly checkout.                                                                           |
| `POLAR_PRODUCT_PRO_MONTHLY` / `POLAR_PRODUCT_PRO_YEARLY`         | Polar product IDs for Pro monthly and yearly checkout.                                                                               |
| `FLUCTARA_BILLING_DB_PATH`                                       | Dedicated SQLite path for checkout sessions, subscriptions, invoices, granted-access entitlements, and webhook ledgers.              |
| `FLUCTARA_BILLING_GRANTED_ACCESS_EMAILS`                         | Comma-, semicolon-, or newline-separated email grants. On startup these grants are persisted into the billing database.              |
| `FLUCTARA_BILLING_GRANTED_ACCESS`                                | JSON grants with optional per-email tier, reason, and expiry metadata.                                                               |
| `FLUCTARA_MAIL_DB_PATH`                                          | Dedicated SQLite path for billing notice outbox rows, sender identities, templates, delivery events, consent, and suppression state. |
| `FLUCTARA_MAIL_BILLING`                                          | Billing sender and reply-to mailbox for mandatory billing notices. Defaults to `billing@fluctara.com`.                               |
| `FLUCTARA_MAIL_BILLING_REPLY_TO`                                 | Optional reply-to override for billing notices.                                                                                      |
| `FLUCTARA_OFFLINE_LEASE_SIGNING_KEY` / `FLUCTARA_OFFLINE_LEASE_KEY_ID` | Active Ed25519 private seed (32 bytes, unpadded URL-safe base64) and its key id for offline listening leases. Without them no lease is issued. |
| `FLUCTARA_OFFLINE_LEASE_VERIFY_KEYS`                             | Optional JSON object of key id to 32-byte public key, for lease keys retired during a rotation.                                       |

Grant eligibility reads the persisted row for the verified account address on
each request. An operator revocation is therefore visible to a running billing
worker after the database transaction commits. Remove the address from both
the configured grant source and the persisted grants table: removing only
configuration leaves the durable row active, while removing only the row allows
configuration to re-seed it on the next worker start. Product grants do not
confer the separate operator role; remove an operator ID through its own role
configuration and verify it independently. A request already in progress may
have resolved rights before the removal commits. This is an operator procedure,
not a customer-facing revocation endpoint.

Changing a verified account email is different from revocation: the account's direct grant is withheld immediately. After a distinct operator verifies the new identity, the old address must first be removed from both configured grant sources; the `/api/v1/auth/email/change/approve-grant` operation then transfers any persisted old-address grant and releases the account hold. Its billing transaction also records a durable old-address retirement, so a stale configuration cannot re-seed the old grant after restart. Approval of an account with no old grant releases the hold without creating an entitlement. The old address remains reserved against registration. This procedure does not alter Polar or Stripe subscription records.

For JSON grants, an omitted or explicit `null` `expires_at` means no expiry.
A present malformed, blank, or non-string expiry never creates a lifetime grant;
an invalid configured entry is skipped, and a corrupt stored expiry is withheld
on entitlement reads. Skipping an invalid entry does not revoke a previously
persisted grant: use the two-source revocation procedure above.
