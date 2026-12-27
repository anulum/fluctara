<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Number of sensor sockets of an account
-->

# Added (2026-12-27 — number of sensor sockets)

- An account may hold 20 sockets of `/ws/devices` and `/ws/closedloop` open at
  a time. One more receives an error frame with the code
  `socket_limit_reached` and closes with 1013.
