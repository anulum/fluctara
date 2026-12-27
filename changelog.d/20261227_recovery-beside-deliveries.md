<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Recovery beside other deliveries
-->

# Fixed (2026-12-27 — recovery beside other deliveries)

- The recovery of provider messages leaves an entry alone that another delivery
  has finished in the meantime. Until now it could mark a finished refund or
  payment as failed again.
- A refund that the database refuses to write down is no longer counted as a
  failure of its payment, and it does not stop the recovery of other entries.
