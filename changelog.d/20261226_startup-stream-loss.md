<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Stream loss during startup
-->

# Fixed (2026-12-26 — Stream loss during startup)

- Avoid reporting a successful connection when the device has already
  disconnected during startup, including a failure on the first read.
