<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Default day of summaries and forecasts
-->

# Fixed (2026-12-23 — default day of the watch summary and the cycle forecast)

- `GET /api/v2/apple-watch/daily-summary` without a `date` took the day from
  the time zone of the server, while the samples carry UTC. On a server in
  another zone it returned an empty summary around midnight. It now takes the
  current UTC day.
- The cycle values and their forecast start on the current day in the
  account's time zone, or in UTC when the account has none.
