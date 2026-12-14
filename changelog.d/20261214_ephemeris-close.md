<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — The ephemeris file is closed with its reader
-->

# Fixed (2026-12-14 — the ephemeris file is closed with its reader)

- `SpkEphemeris` closes its JPL file when the reader goes away, including when
  the process-wide cache that holds it is cleared, and gains `close()`.
