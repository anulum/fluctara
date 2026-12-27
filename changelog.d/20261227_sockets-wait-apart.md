<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — A slow device connection holds back only itself
-->

# Fixed (2026-12-27 — a slow device connection holds back only itself)

- A command of `/ws/devices` or `/ws/closedloop` that waits for a device or for
  the payment provider no longer holds back the sensors of other accounts.
  Calls that may wait long have 32 threads of their own.
- The plan check of the paid routes, the paid sockets and the history lists
  waits in the same threads, eight questions of one account at a time.
- A connected device takes no server thread while its next sample is awaited.
- Closing a socket disconnects its devices beside the other connections. The
  whole server used to stand still until each device had stopped.
