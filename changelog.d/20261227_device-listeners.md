<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Device listeners
-->

# Fixed (2026-12-27 — Device listeners)

- Stop pending samples from reaching a device listener after removal,
  even when the same queue subscribes again.
- Keep other listeners running when a queue closes. Mark discarded
  samples as complete so a consumer can finish waiting for its queue.
