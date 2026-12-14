<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Billing and export stores close when dropped
-->

# Fixed (2026-12-14 — billing and export stores close when dropped)

- The listening store, the resource ledger, queue and results, and the Studio
  export store close their SQLite connection when the store is dropped
  without `close()`.
