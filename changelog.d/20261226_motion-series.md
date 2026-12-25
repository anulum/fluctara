<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Motion validation
-->

# Fixed (2026-12-26 — Multi-phase motion validation)

- The offline validator reads the landmark series once per report. All
  targets use the same reference points and held-out indices even if a
  later acquisition replaces the series file during mask comparison.
  The 256 KiB limit applies to the bytes read.
