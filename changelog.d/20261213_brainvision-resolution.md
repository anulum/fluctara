<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — BrainVision amplitude scaling
-->

# Fixed (2026-12-13 — BrainVision amplitude scaling)

- Imported EEG values now reflect each BrainVision channel's resolution.
  The reader rejects invalid scales and samples that would overflow or
  silently round to zero during conversion.
