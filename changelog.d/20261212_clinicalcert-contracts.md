<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Clinical trial records
-->

# Changed (2026-12-12 — Clinical trial records)

- Documented how the in-memory suite stores local submissions and counts
  enrollments without retaining participant details.
- Added regression checks for the enrollment limit and for changes to event
  snapshots that could otherwise alter trial metrics.
- The in-memory trial manager now assigns event IDs and timestamps itself.
  Edits to report inputs or receipts leave stored events unchanged. A supplied
  `serious` flag must be a boolean.
