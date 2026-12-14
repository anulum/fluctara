<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Account stores no longer crash the interpreter when dropped
-->

# Fixed (2026-12-14 — account stores no longer crash the interpreter when dropped)

- Creating and dropping account stores in the main thread while other threads
  used stores of their own could end the process with a segmentation fault.
  The defect was introduced on 2026-12-14 and never released.
