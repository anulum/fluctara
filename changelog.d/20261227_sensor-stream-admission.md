<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Sensor stream admission
-->

# Changed (2026-12-27 — Sensor stream admission)

- The Python projector now handles sampling rates and stream limits
  separately from phase calculations. The limit remains 64 active
  streams. Disconnecting one sensor makes room for another.
