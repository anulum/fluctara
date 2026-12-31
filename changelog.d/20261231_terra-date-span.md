<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Terra date span
-->

# Fixed (2026-12-31 — Terra date span)

- Simulated Terra data routes (`/api/v2/terra/data/*`) accept an inclusive date
  range of at most 90 days, matching the neighbouring wearable routes, and
  answer 400 for a longer span.
