<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Limit on sensor stream names
-->

# Fixed (2026-12-27 — limit on sensor stream names)

- `/ws/devices` and `/ws/closedloop` answer the 129th name of a sensor stream
  with an error frame and stay open. The connection used to end there, and
  with it the devices that it held.
