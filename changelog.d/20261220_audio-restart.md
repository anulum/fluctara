<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Audio restart verification
-->

# Fixed (2026-12-20 — audio storage restart tests)

- Audio restart tests now stop the original workers before changing the shared
  storage budget. ZIP retries verify that the refused key stays closed and a
  fresh key consumes exactly one operation after capacity increases.
