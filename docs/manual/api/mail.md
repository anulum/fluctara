# Mail Preferences

**Module:** `src/fluctara/api/v1/mail.py` **Store:** `src/fluctara/mail/sqlite_store.py` **Inbound store:** `src/fluctara/mail/inbound_store.py` **Prefix:** `/api/v1/mail`

The mail API exposes authenticated preference and consent state for the durable mail subsystem. It does not send email directly. Mail delivery remains outbox-first and sink-safe unless the separate SMTP/IMAP provider readiness gates are implemented and explicitly enabled.

## Preference Rules

Mandatory account, security, billing, and product-notice mail stays enabled. Those messages are required for account operation, security, legal notice, or contract/accounting purposes and cannot be disabled by the user preference API.

Optional mail is controlled by explicit consent decisions:

| Field               | Purpose     | Meaning                                                    |
|---------------------|-------------|------------------------------------------------------------|
| `digest_enabled`    | `digest`    | User-selected summaries and digests.                       |
| `research_enabled`  | `research`  | Optional research invitations or follow-up messages.       |
| `marketing_enabled` | `marketing` | Optional product updates, launch announcements, or offers. |

Updating one of these optional fields appends a consent decision in `mail_consents` with source `authenticated_preferences`. Disabling an optional purpose records a withdrawal decision. The mail policy reads the latest consent state before queueing optional mail.

Authenticated unsubscribe requests are stricter than preference updates. They disable the selected optional purpose, append a withdrawal row with source `authenticated_unsubscribe`, and add a matching `mail_suppressions` row so future optional sends are blocked by the policy layer even if an old consent row exists.

Public unsubscribe links use single-use, expiring, hash-only tokens stored in the mail database. The raw token is returned only when a link is issued for an email footer; it is never persisted. Confirming a valid token records source `public_unsubscribe_link` and returns no recipient email address.

## Endpoints

| Method | Path                             | Request Model                   | Description                                                                                                                                     |
|--------|----------------------------------|---------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/preferences`                   | ---                             | Return required-mail flags, optional preference flags, preferred locale, and effective optional consent state for the authenticated account.    |
| PATCH  | `/preferences`                   | `MailPreferencesPatch`          | Update optional mail preferences for the authenticated account and append consent audit rows for each optional purpose included in the request. |
| POST   | `/unsubscribe`                   | `MailUnsubscribeRequest`        | Withdraw consent for one optional purpose and suppress that purpose for the authenticated account email.                                        |
| GET    | `/unsubscribe/confirm?token=...` | ---                             | Public one-click optional-mail unsubscribe confirmation. No bearer token is required.                                                           |
| POST   | `/unsubscribe/confirm`           | `MailUnsubscribeConfirmRequest` | Public JSON-body optional-mail unsubscribe confirmation. No bearer token is required.                                                           |

`MailPreferencesPatch` only accepts optional fields:

``` json
{
  "digest_enabled": true,
  "research_enabled": false,
  "marketing_enabled": false,
  "preferred_locale": "en"
}
```

Required-mail fields such as `security_enabled`, `account_enabled`, `billing_enabled`, and `product_notice_enabled` are response-only. Sending them in the PATCH body is rejected.

`MailUnsubscribeRequest` accepts only optional purposes:

``` json
{
  "purpose": "marketing"
}
```

`purpose` must be one of `digest`, `research`, or `marketing`. Mandatory purposes such as `security`, `account`, and `billing` are rejected before business logic runs.

`MailUnsubscribeConfirmRequest` accepts only the raw public token:

``` json
{
  "token": "opaque-token-from-email-footer"
}
```

Valid public confirmation responses contain no recipient PII:

``` json
{
  "unsubscribed": true,
  "purpose": "marketing"
}
```

Optional templates marked `requires_unsubscribe` must receive an `unsubscribe_url` render variable before they can be queued.

## Inbound Intake

`fluctara.mail.inbound` provides the initial provider-neutral inbound mail boundary for WebHouse IMAP role mailboxes. The implementation is intentionally disabled for network polling until role mailboxes, credentials, readiness evidence, and controlled seed-send evidence are complete.

The intake service can classify already-fetched metadata for these production paths:

| Classification                                 | Source                                             | Handling                                                                                                                                                       |
|------------------------------------------------|----------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `bounce`                                       | Delivery-status reports or provider bounce notices | Stores hashed metadata, records review-required event, and suppresses optional `digest`, `research`, and `marketing` sends for permanently failed recipients FLUCTARA has sent mail to. |
| `support` / `security` / `privacy` / `billing` | Role mailbox messages                              | Stores review-required metadata only. No account, billing, privacy, or support action is executed from inbound mail.                                           |
| `blocked_attachment`                           | Any inbound message with attachments, or over 10 MiB | Stores a blocked review event. Attachments remain disabled until malware scanning, size limits, and retention rules are implemented.                           |
| `unknown`                                      | Other inbound mail                                 | Stores hashed metadata for manual review.                                                                                                                      |

`SQLiteInboundMailStore` stores provider message IDs, classifications, sender domains, payload hashes, subject hashes, recipient hashes, suppression decisions, and bounded metadata. It does not store raw message bodies, raw subjects, or raw bounce recipient addresses.

`build_imap_intake(IMAPIntakeConfig())` returns a disabled adapter by default. Enabling it requires `FLUCTARA_IMAP_ALLOW_REAL_POLL=true`, TLS, configured role credential environment names, an allowlisted mailbox role, a bounded message cap, and a mail-readiness JSON report with `deployment_safe` and `dns_tls_ready` set. Polling stores only review-safe metadata, hashes, bounce suppressions, and review-required events; it does not auto-execute support, billing, privacy, or security actions.

Polling connects over TLS with certificate and host-name verification and a 30-second socket timeout, examines `INBOX` read-only and fetches with `BODY.PEEK[]`, so role-mailbox flags stay as people left them. Each message is identified by the mailbox's `UIDVALIDITY` and its UID (`imap:<uidvalidity>:<uid>`) and ingested once, with or without a `Message-ID`; each poll takes the oldest messages not yet ingested, up to the message cap. A message the server reports as larger than 10 MiB, or whose size it does not report, is read from its header only; its event is classified `blocked_attachment` and records the size and that the body was withheld. A bounce names permanently failed recipients — each `X-Failed-Recipients` address, or each delivery-status block whose `Action` is `failed` or whose `Status` is 5.x.x, including the fields of a `message/delivery-status` part — and delayed-delivery notices name none. Anyone can send a message that looks like a bounce, so optional mail is suppressed only for failed recipients that FLUCTARA has sent mail to, and at most 100 recipients of one bounce are considered. The event keeps the first failed recipient's hash, the count and domains of the recipients considered, and how many were verified and suppressed.

## Response

``` json
{
  "user_id": "usr_abc123",
  "security_enabled": true,
  "account_enabled": true,
  "billing_enabled": true,
  "product_notice_enabled": true,
  "digest_enabled": true,
  "research_enabled": false,
  "marketing_enabled": false,
  "preferred_locale": "en",
  "updated_at": "2026-06-27T09:30:00+00:00",
  "consents": {
    "digest": true,
    "research": false,
    "marketing": false
  }
}
```

## Configuration

`FLUCTARA_MAIL_DB_PATH` selects the SQLite database that stores preferences, consent decisions, templates, sender identities, hash-only unsubscribe tokens, outbox rows, suppressions, delivery events, and inbound intake metadata. The API uses the same process-wide mail provider as the outbox, so tests and staging keep the sink-safe default transport.
