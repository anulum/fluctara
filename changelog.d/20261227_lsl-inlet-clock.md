<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — LSL inlet clock measurements
-->

# Fixed (2026-12-27 — LSL inlet clock measurements)

- Signal and marker inlets now use the same clock measurement. A jump too
  large to record clears the previous estimate. Frames use the receive time
  until the next valid measurement restores the source clock.
