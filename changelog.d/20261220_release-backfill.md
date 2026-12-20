<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Database upgrades
-->

# Changed (2026-12-20 — Database upgrades)

- When upgrading an older database through revision `f9a0b1c2d3e4`, fill
  missing values without updating complete rows in the generic store,
  notification escalation policies and questionnaire responses. Databases
  already at or beyond this revision need no additional migration.
