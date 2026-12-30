<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — BrainFlow sample times
-->

# Fixed (2026-12-30 — BrainFlow sample times)

- Report backwards steps within a block and between successive blocks
  of the same preset, even if the final timestamp catches up.
- Keep signal samples when a timestamp is invalid. Omit the affected
  block's timing without disturbing the clock used by subsequent blocks.
