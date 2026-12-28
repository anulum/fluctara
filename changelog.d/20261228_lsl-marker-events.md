<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — LSL marker events
-->

# Fixed (2026-12-28 — LSL marker events)

- Reject empty channel lists during direct marker conversion. A single
  empty string still produces a text marker labelled `empty`.
- Convert saved LSL marker streams with `LslMarkerEventFactory` using
  the recorded metadata, arrival times and clock measurements.
