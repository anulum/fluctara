<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Session blueprints
-->

# Changed (2026-12-12 — Session blueprints)

- Rank protocol goals from one read of the account's session reports.
  Completed reports beyond the previous million-row cutoff now count.
- Require positive whole seconds for plans and nonnegative whole seconds
  for elapsed time. Reject invalid template weights with HTTP 422 before
  saving a template or generating a plan from an existing one.
