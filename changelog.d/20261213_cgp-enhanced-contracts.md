<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — CGP enhanced forecast contracts
-->

# Fixed (2026-12-13 — CGP enhanced forecast contracts)

- `POST /api/v2/cgp-enhanced/daily-forecast` now enforces strict JSON types,
  rejects unknown fields and non-finite `transits` values with HTTP 422, and
  filters `current_retrogrades` to trimmed, deduplicated retrograde-capable
  planets (`mercury` to `pluto`), excluding non-retrograde luminaries.
- `/api/v2/cgp-enhanced/*` path lookups now trim outer whitespace, return
  detached deep-copied catalogue snapshots, publish strict OpenAPI schemas,
  and are documented in both cosmic-ephemeris API guides.
