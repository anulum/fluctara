<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Sockets that wait
-->

# Fixed (2026-12-30 — sockets that wait)

- A tab that stops reading no longer keeps the notifications of an account from
  its other tabs, and a tab that opens or closes meanwhile no longer ends the
  delivery.
- The notification socket asks the database outside the event loop. A busy
  database holds up only the client that asked.
- The socket of the coherence steps does the same, and gives its database
  connection back before it answers. Steps from two tabs of one account still
  follow one after the other.
