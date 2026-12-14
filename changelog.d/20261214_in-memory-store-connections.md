<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — In-memory stores close their shared connection when dropped
-->

# Fixed (2026-12-14 — in-memory stores close their shared connection when dropped)

- An in-memory account, audit, claim, delivery-receipt, evidence-graph,
  closed-loop mirror or shared-counter store closes its shared SQLite
  connection when the store is dropped without `close()`.
