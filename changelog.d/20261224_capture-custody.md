<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Raw audio capture
-->

# Fixed (2026-12-24 — Raw audio capture)

- The routing probe now preserves another writer’s recording if both choose
  the same path. It refuses symbolic links at the destination and publishes
  only complete recordings. Optional raw capture requires a filesystem that
  supports hard links.
