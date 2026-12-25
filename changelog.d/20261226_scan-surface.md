<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Scan surface extraction
-->

# Fixed (2026-12-26 — Scan surface extraction)

- The offline registration script uses NumPy below 2.5 with scikit-image
  0.26 so that extracting a surface from a labelled scan works when
  deprecation warnings are treated as errors.
