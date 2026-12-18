<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — The coverage and docstring floors rise to the last green measurement
-->

# Changed (2026-12-18 — the coverage and docstring floors rise to the last green measurement)

- The combined coverage floor rises from 99.87 % to 99.94 %: run 50250787526 at 39843cb8
  measured 162,579 of 162,665 statements and branches (99.9471 %).
- The unit-lane floor rises from 99.73 % to 99.75 %, under the 99.76 % that the same run
  reported at two decimals. `make coverage` uses the same floor.
- The interrogate docstring floor rises from 87.978618 % to 88.65754 % (15,414 of 17,386
  items). The target is 100 %: every green run that measures more raises a floor again,
  and no floor is ever lowered.
