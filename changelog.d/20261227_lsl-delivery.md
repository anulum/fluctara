<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — LSL subscriptions
-->

# Fixed (2026-12-27 — LSL subscriptions)

- Stopping or replacing a signal receiver inside the raw LSL callback
  now cancels delivery of that frame. A marker receiver that stops at
  the first event also drops the rest of that batch. A new receiver
  starts with the next batch.
