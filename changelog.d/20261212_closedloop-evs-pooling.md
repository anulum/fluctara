<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Closed-loop EVS pooling
-->

# Fixed (2026-12-12 — Closed-loop scoring)

- Restarting a closed loop clears the previous headset’s partial EVS window.
  A packet still being processed cannot seed the next headset’s first score.
- Verify the score reported by a closed-loop adaptation with concurrent
  256 Hz and 512 Hz streams, a flat electrode and a late headset. Check
  that invalid rates and unlabelled packets cannot dilute a named stream.
