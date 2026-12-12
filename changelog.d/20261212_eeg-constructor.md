<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — EEG configuration
-->

# Fixed (2026-12-12 — EEG configuration)

- Both Python EEG constructors now raise `ValueError` for invalid sampling
  rates and FFT window sizes before the engine builds a plan.
