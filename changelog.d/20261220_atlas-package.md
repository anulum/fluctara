<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Anatomical reference integrity
-->

# Added (2026-12-20 — Anatomical reference integrity)

- Verify installed reference assets during release packaging. Verify each
  response before caching it and return a non-cacheable 503 if the local
  reference is unavailable or differs from its published digest.
