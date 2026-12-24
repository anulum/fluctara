<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Tracker refresh
-->

# Fixed (2026-12-24 — Tracker refresh)

- Preserve renewed tracker credentials when a provider identity lookup
  fails. The next sync checks identity before importing. A changed
  identity disconnects the account without deleting earlier readings.
- When disconnecting Oura, WHOOP or Withings, try to renew an expired
  access token once for remote cleanup after removing local access.
