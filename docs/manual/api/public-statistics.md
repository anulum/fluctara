<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Public statistics API
-->

# Public Statistics API

Aggregate figures that the website may show. No account or token is needed.

## Registered users

**GET** `/api/v1/public/statistics`

Returns the public part of the newest daily snapshot:

| Field              | Type            | Meaning                                                                                  |
|--------------------|-----------------|------------------------------------------------------------------------------------------|
| `as_of`            | string or null  | UTC day of the snapshot (`YYYY-MM-DD`)                                                   |
| `registered_users` | integer or null | Registered accounts that hold no permanent team grant (owner, administrator, author)    |
| `schema`           | string          | `fluctara.public-statistics.v1`                                                          |

Before the first snapshot both values are `null`; the service never estimates them. The response may be cached for one hour (`Cache-Control: public, max-age=3600`). The website reads it under the application's CORS policy, whose default origins include `https://fluctara.com` and `https://www.fluctara.com`.

The endpoint never counts live. It reads the newest row of the `user_statistics_snapshots` table.

## Daily snapshot

`fluctara ops user-statistics-snapshot` writes that row once per UTC day. The `fluctara-user-statistics.timer` systemd unit runs it at 00:15 UTC.

- **Sources.** It counts accounts in the auth store against the access grants and subscriptions in the billing store. Both stores are opened read-only.
- **Privacy.** The counting runs inside SQLite, so no address or identifier reaches the application.
- **Stored counts.** A row keeps:
  - total, internal and external accounts;
  - external accounts with a verified e-mail;
  - accounts with at least one passkey;
  - active or trialling subscriptions.

  Only `registered_users` (the external count) is published.
- **Internal accounts.** An account is internal when its address holds a grant whose reason starts with `permanent_`.
- **Append-only.** Rows cannot be changed or deleted: on SQLite, triggers refuse `UPDATE` and `DELETE`. A second run on the same day keeps the first row.
- **Missing stores.** If either store is missing or unreadable, the command exits with status 2 and writes nothing.
