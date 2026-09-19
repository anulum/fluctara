# Product-grant operator recovery

This runbook governs **product access only**. It does not authorise a production mutation, operator-role change, publication, or payment-provider change. Lifetime Enterprise grants retain Enterprise limits. Grant changes are made through `/api/v1/operations/grants`; never edit the SQLite rows directly.

## Before an action

1. Confirm the owner-approved target user ID and intended tier through an authorised identity channel. Do not infer the target from a name or email in a support ticket. Verify that the account's current email is verified and that an independent active operator is acting; self-grant and self-revocation are refused.
2. Check the environment-backed grant sources. An existing source with different terms blocks apply. Remove a source before revocation, using the governed production-configuration process and a recoverable backup. Do not place a real address, token or secret in a ticket or terminal transcript.
3. Take a verified backup of the billing database and preserve the configuration version. A backup of SQLite must be consistent with WAL; copying only the main database file is insufficient. Record the operator, target user ID, purpose, backup reference and change window privately.

## Apply or revoke

Call `POST /preview` with `target_user_id`, `action`, a printable reason, and `tier` only for apply. Inspect the current tier and the hashed email against the independently verified account. Pass the unchanged fields, `preview_sha256`, and a unique operation ID to `POST /apply`. A 409 means stop and reconcile the account, source configuration or changed preview; do not guess a new value. Preserve the operation ID. Retry only with that same ID and identical request after a transport failure. `GET /actions/{operation_id}` is the durable readback; compare `grant_active` and target ID with the intended outcome, then independently check the target account's membership using an authenticated target session when available. A configuration readback or HTTP 200 alone is not that acceptance.

The billing receipt records action, operator ID, target ID, canonical address, tier, reason, preview digest and timestamp. Public API responses include only an address digest. Keep the receipt private and redact identities when reporting. The auth audit also records successful new mutations; a replay does not create another mutation.

## Identity change, recovery and rollback

A verified email change invalidates old sessions, reserves the old address, and suspends product and operator rights separately. A different active operator must approve a grant transfer only after the old configuration source is retired. When the owner instead chooses to remove access, the operator uses `/api/v1/auth/email/change/approve-grant-revoke`; it tombstones the old source and releases only the product hold, without transferring a grant. A grant already present at the new address blocks either outcome until independently resolved. If no independent operator remains, leave the hold in place and use the separate governed break-glass operator-identity process; never self-approve or clear flags in SQL.

If `/apply` reports that identity changed after a billing commit, read the receipt and current account/email state. The account-bound row is dormant for another identity; do not repeat the operation under a new ID until the stale row is explicitly reconciled. A revoke adds a tombstone and survives restart even if a stale environment source returns. To reverse a mistaken revoke for the same verified account, preview and apply a new owner-approved grant action with a new operation ID; this clears its revocation tombstone. Do not restore an old database over newer payment state merely to undo one grant. Production acceptance requires authenticated target readback, restart check, and a separate operator-role check; no local test substitutes for those checks.
