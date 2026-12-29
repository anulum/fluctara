<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — HEAD requests
-->

# Fixed (2026-12-29 — HEAD requests)

- An API route answers a HEAD request only when it declares HEAD. FastAPI 0.170 would run the GET function of every route for it, and a paid route would run without the plan check.
