<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Tenant usage persistence
-->

# Fixed (2026-12-12 — Tenant usage persistence)

- The v1 tenant usage endpoint now saves increments and returns the updated
  totals. Counters and the latest 500 usage events survive restarts.
  Deleting the tenant removes both. Nonfinite totals return HTTP 422.
