<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Protocol intelligence request contracts
-->

# Fixed (2026-12-13 — Protocol intelligence request contracts)

- Typed `/api/v1/intelligence` optimiser and monitor request models now reject
  unknown optimisation goals, non-numeric or non-finite outcome parameters,
  empty or unpaired biometric state transitions, blank monitoring session IDs
  or sources, and negative monitoring metrics with HTTP 422 instead of 500 or
  silent Q-table skips.
- Updated both `/api/v1/intelligence` API guides so `/monitor/start` documents
  bearer-token identity and the request examples match the validated schemas.
