<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Payment messages that never finished
-->

# Fixed (2026-12-27 — payment messages that never finished)

- A partial refund that failed five times could never be finished, because the
  provider shows such an order as paid. It is now recorded, and the access stays.
- When the provider cannot be asked about an order, its stored, signed message
  is applied. Until now an outage of the provider held it up.
- A message that waits for its next attempt no longer takes the place of a due
  one in the limit of the recovery, and `examined` no longer counts it.
