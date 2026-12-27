<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Recovery without an operator
-->

# Added (2026-12-27 — recovery without an operator)

- The server finishes stored messages of the payment provider by itself: once a
  minute (`FLUCTARA_COMMERCE_RECOVERY_SECONDS`), up to 20 due messages in a
  round. Until now a payment or a refund that failed when it arrived waited for
  an operator. Of several server processes, one does the round.
- A message that failed five times is tried again after pauses that grow to one
  day, up to 100 times. The operator's recovery still takes it at once.
- `GET /ready` reports `workers` as `unavailable` while these rounds cannot
  reach the database.
