<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — SQLite startup
-->

# Fixed (2026-12-20 — initial SQLite schema creation)

- New databases create ORM tables and indexes in one transaction, reducing
  startup writes. A failed index no longer leaves a partial schema or replaces
  an active engine.
