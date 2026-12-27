<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Apple Watch averages
-->

# Fixed (2026-12-27 — Apple Watch averages)

- Keep session and daily heart rate and RR averages finite when summing
  large readings overflows. Preserve small remainders when readings of
  opposite signs cancel.
