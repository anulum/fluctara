<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Device connection errors
-->

# Fixed (2026-12-26 — Device connection errors)

- Return HTTP 503 or a WebSocket error when BrainFlow cannot open a board.
  Keep driver details in server logs and allow a retry on the same socket.
