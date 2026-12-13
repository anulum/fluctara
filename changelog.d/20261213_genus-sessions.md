<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — GENUS session tracking
-->

# Fixed (2026-12-13 — GENUS session tracking)

- GENUS v5 now records each session result once. Repeated completion
  requests return HTTP 409 and leave the original result intact.
- Qualifying sessions on the same UTC date count as one streak day.
  The next qualifying session after a missed day starts a new streak.
