.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Secure Commerce Delivery Operations

Secure Delivery Recovery Runbook
================================

This runbook governs paid bytes after an entitlement exists. It does not grant
provider, deployment, publication, or product/price authority.

Asset custody layout
--------------------

Set ``FLUCTARA_COMMERCE_ASSET_ROOT`` to an absolute protected directory. Store
each immutable file as ``<root>/<sha256[0:2]>/<sha256>``. The catalogue's asset
passport remains the identity authority. Do not use customer filenames,
symlinks, redirects, or provider URLs as custody paths.

Before enabling delivery:

1. Restore the application database and asset root from independent backups.
2. Run ``alembic upgrade head``.
3. For every orderable passport, assert regular-file status, exact byte length,
   and SHA-256. Missing or corrupt bytes must keep delivery unavailable.
4. Verify the service account can read but cannot rewrite the asset root.
5. Exercise an account-bound partial range, resume with the remaining range,
   full digest verification, and completed-ticket replay rejection.
6. Exercise a passwordless guest purchase with every purchased format, a signed
   file URL, a partial range, a refund revocation, and recovery without creating
   an account.

Interruption and account recovery
---------------------------------

The app downloads fixed ranges and retains only a verified prefix checkpoint
in memory. If a request is interrupted, it requests a fresh ticket and resumes
from that offset. A completed or expired ticket is never reopened. An active
entitlement may always request a new ticket, which provides legitimate
re-download without extending stale bearer authority.

``GET /api/v1/order-delivery/export`` is independent of Polar and therefore
remains available during provider outage or exit. The export includes the
owner-safe order history and immutable asset passports, plus a canonical
SHA-256. It contains no checkout token, delivery token, provider credential,
customer payment details, or asset bytes.

Backup and restore drill
------------------------

1. Back up the database and digest-addressed root as separate encrypted sets.
2. Restore them into isolated paths and point an isolated service at both.
3. Verify the export digest and all restored asset passports.
4. Confirm a foreign account, wrong token, expired ticket, repeated completed
   range, and completed ticket all fail.
5. Confirm a two-range download reconstructs the exact catalogue digest.
6. Record counts and digests, never bearer values or raw customer data.

Offline-vault limits
--------------------

The app encrypts with AES-GCM using a PBKDF2-SHA-256 key derived from a
passphrase that Fluctara never receives or stores. Losing that passphrase loses
that browser copy; the account can re-download while entitlement remains
active. Clearing browser storage removes the local ciphertext. Offline custody
is a last-verified snapshot and cannot prove current refund or revocation state.
This is intentionally not destructive DRM: it does not impair safety records,
purchase export, provider exit, account recovery, or legitimate backups.
