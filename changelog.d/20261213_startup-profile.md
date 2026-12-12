<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Application startup measurements
-->

# Changed (2026-12-13 — Application startup measurements)

- Measure server import, first application construction and repeated construction separately with the Python startup profiler. Both manuals now explain how to compare wall and CPU time with and without coverage and which limits the startup tests enforce.
- Defer storage imports until application lifespan entry so importing the server leaves the database and mail packages unloaded.
