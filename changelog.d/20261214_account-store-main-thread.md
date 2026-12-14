<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Account stores close a main-thread connection when dropped
-->

# Fixed (2026-12-14 — account stores close a main-thread connection when dropped)

- An account store built and dropped in the main thread without `close()`
  closes that thread's SQLite connection when the store is dropped.
