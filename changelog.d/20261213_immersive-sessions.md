<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Immersive sessions
-->

# Fixed (2026-12-13 — Immersive sessions)

- Concurrent first requests now share one journey catalogue in each
  server process, so a journey ID remains valid on the next request.
- Immersive sessions reject non-finite numbers in nested spatial and
  noise settings before saving them.
