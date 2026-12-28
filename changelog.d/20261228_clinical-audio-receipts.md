<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Clinical audio render checks
-->

# Fixed (2026-12-28 — Clinical audio render checks)

- When a clinical audio request returns HTTP 202, the route tests follow
  the original operation. They check the downloaded WAV against the
  recorded checksum and the expected audio format.
