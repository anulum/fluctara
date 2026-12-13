<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Adaptive session identifiers
-->

# Fixed (2026-12-13 — Adaptive session identifiers)

- Reject empty identifiers, URL dot segments, slashes and ASCII control
  characters before allocating an adaptive session. Clients can still
  use names containing spaces and Unicode by encoding each path segment.
