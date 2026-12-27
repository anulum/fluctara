<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Orders in several server processes
-->

# Fixed (2026-12-27 — orders in several server processes)

- Payment messages, claims, revocations and download grants of one order take
  turns, also between server processes that share the database. A refund that
  arrives in one process while another one applies its payment ends the access at
  once. Until now it could wait for an operator while the access stayed.
- A download that may be used once is given out once, also when two server
  processes are asked for it at the same time.
