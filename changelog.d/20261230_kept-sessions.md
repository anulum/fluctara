<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Sessions of the compatibility sockets
-->

# Fixed (2026-12-30 — sessions of the compatibility sockets)

- An account keeps at most 16 sessions of each kind on `/ws/biometrics`,
  `/ws/adaptation` and `/ws/audio`, and at most 64 KiB in one of them. Before,
  every client ID and every setting stayed in memory until the server stopped.
- `data` and `params` that are no object are refused by name. The sockets
  reported an update although they had taken nothing from them.
