<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — SQLite writes
-->

# Fixed (2026-12-23 — SQLite writes)

- A short clash between SQLite writers can now clear before a session record is saved. The store retries the lock once before writing and reports a persistent lock to the caller.
