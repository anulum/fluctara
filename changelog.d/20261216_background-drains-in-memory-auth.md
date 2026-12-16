<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Background drains leave an in-memory auth database to requests
-->

# Fixed (2026-12-16 — background drains and the in-memory auth database)

- With the auth stores in memory (the dev and test default), the security-notice
  worker and the passkey recovery drain no longer read the stores' one shared
  SQLite connection from their own threads. A store reset that closed that
  connection under a running drain crashed the interpreter with a segmentation
  fault. Requests still drain such a database; a named auth database, as in
  production, is drained in the background as before.
