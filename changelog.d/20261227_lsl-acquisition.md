<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — LSL profile acquisition
-->

# Fixed (2026-12-27 — LSL profile acquisition)

- Live LSL acquisition now rejects a recording window if unit conversion
  produces an infinite value or a corrected timestamp is not finite.
  The error identifies the affected channel or the timestamp.
