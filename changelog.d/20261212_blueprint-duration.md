<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Session blueprint timing
-->

# Fixed (2026-12-12 — Session blueprint timing)

- Generated plans now preserve the requested duration across stages for
  built-in profiles and templates with nonnegative weights and a positive
  total. Previously each stage lost its fractional seconds. A 103-second
  focus plan could finish three seconds early.
