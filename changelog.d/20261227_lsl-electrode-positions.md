<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — LSL electrode positions
-->

# Fixed (2026-12-27 — LSL electrode positions)

- The live LSL adapter now converts electrode positions from metres and
  centimetres to millimetres, as the profile reader does. If a position
  uses an unknown unit or exceeds the numeric range, the adapter omits
  that position and keeps the signal and its units.
