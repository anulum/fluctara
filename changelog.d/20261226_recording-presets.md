<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — BrainFlow recording preset validation
-->

# Fixed (2026-12-26 — BrainFlow recording presets)

- Reject a recording before opening files if the board lacks an audited
  layout for any supplied preset. Catalogue playback now applies the same
  check as playback by board ID. Preset IDs must be integers.
