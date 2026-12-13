<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Protocol session retries
-->

# Fixed (2026-12-13 — Protocol session retries)

- Repeating `next` or `stop` after a v2 protocol session ends now
  returns the original final state. A late request can no longer
  advance a stopped session or replace its end time.
