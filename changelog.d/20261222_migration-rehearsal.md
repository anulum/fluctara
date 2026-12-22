<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Migration rehearsal
-->

# Fixed (2026-12-22 — Migration rehearsal)

- `fluctara ops sqlite-safety-gate` now points the claim-lifecycle database at
  its restored copy too. The migration and the smoke test of a rehearsal ran
  with the setting of the live database.
