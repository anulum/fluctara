<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Heart rate sample counts
-->

# Fixed (2026-12-25 — Heart rate sample counts)

- Synthetic heart rate now counts each emitted R–R interval once. Empty
  generator ticks no longer advance the last sample time. Combined EEG
  and heart rate batches keep the original EEG sample count.
