<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Evidence graph transactions
-->

# Fixed (2026-12-20 — evidence graph transactions)

- Evidence graph corrections now check the stored history before appending a revision.
  If verification fails during creation or correction, the database rolls back the entire write.
