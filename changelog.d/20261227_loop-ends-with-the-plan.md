<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — End of a plan during a session
-->

# Fixed (2026-12-27 — end of a plan during a session)

- A running closed loop on own readings ends when its membership ends, also
  when the readings arrive over the device socket. Until now the plan was
  checked only at the start. The check runs beside the readings, and an
  outage at the payment provider does not end a running loop.
- A guided session that takes over a loop of an ended plan goes on without the
  adaptation rules, as on every other plan.
