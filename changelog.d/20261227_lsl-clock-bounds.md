<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — LSL clock bounds
-->

# Fixed (2026-12-27 — LSL clock bounds)

- LSL signals and markers keep arriving when a source timestamp overflows
  during clock correction. The affected frame uses the host receive time
  and carries a warning. The next valid timestamp resumes clock correction.
