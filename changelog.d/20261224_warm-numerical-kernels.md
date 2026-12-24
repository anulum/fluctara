<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Service startup
-->

# Changed (2026-12-24 — first audio stream after startup)

- After sending the first successful readiness response, the service loads
  SciPy in a worker thread. A stream that arrives before the worker finishes
  can still wait for the import.
