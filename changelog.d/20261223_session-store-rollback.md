<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Session storage
-->

# Fixed (2026-12-23 — Session storage)

- Roll back a failed session write before accepting another. A rejected recording batch
  leaves no partial samples for a later request to save.
