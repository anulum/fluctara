<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Finite numbers in messages and research exports
-->

# Fixed (2027-01-01 — Finite numbers in messages and research exports)

- The notification inbox and its live feed refuse non-finite numbers before
  storing a message. Older messages keep their fields and show `null` for
  each unreadable number.
- A non-finite reading in a selected JSON or CSV record stops the research
  export before the account spends a unit. This includes JSON inside a CSV
  cell and the CSV files offered for spreadsheets.
- A room refuses a non-text protocol or chat message without interrupting
  the next message. An old room with an unreadable protocol can start again.
