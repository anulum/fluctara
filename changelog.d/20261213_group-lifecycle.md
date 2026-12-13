<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Group room completion
-->

# Fixed (2026-12-13 — Group room completion)

- Repeated and simultaneous requests to end a room keep its first completion
  time, including when the host already left. Retries return the latest
  room snapshot without writing another version.
