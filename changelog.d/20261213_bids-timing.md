<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — BIDS sample timing
-->

# Fixed (2026-12-13 — BIDS sample timing)

- EEG exports read timestamps without a time zone as UTC, keeping run
  order and sample rates consistent across servers. Conversion refuses
  timing values that cannot be stored in the BrainVision recording.
