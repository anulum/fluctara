<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Python compatibility matrix and service dependency floors
-->

# Fixed (2026-12-10 — align Python dependency floors with server startup)

- Require Starlette 1.7.0 for group WebSocket disconnect handling and Uvicorn 0.50.2 for the default SansIO WebSocket backend.
- Document the full API server install and exercise it against the lowest compatible direct dependencies.
