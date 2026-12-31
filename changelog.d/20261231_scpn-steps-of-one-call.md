<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Steps of one solver call
-->

# Fixed (2026-12-31 — Steps of one solver call)

- `POST /api/v1/scpn/step` and the `step` action of `/ws/scpn` refuse more than
  100,000 steps for every solver, as the manual says. Only the compiled Kuramoto
  solver did. Without the compiled engine a call takes at most 10,000 steps.
