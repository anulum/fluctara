<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — First read of a new worker thread
-->

# Fixed (2026-12-31 — First read of a new worker thread)

- The account, second-factor and email verification stores check their database
  once instead of in every new worker thread. A request no longer waits for
  another write, or fails with "database is locked", only because its thread is new.
