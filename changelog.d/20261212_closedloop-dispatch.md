<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Closed-loop command dispatch
-->

# Fixed (2026-12-12 — Closed-loop command dispatch)

- Cancel a pending frequency change if restoring an earlier revision removes
  the proposal while leaving the session running. Reject its late reply.
- Prevent a nested session transition from waiting on its own account lock.
- Integration tests check that a local stop, a replacement session or a database
  restore cancels a pending frequency change after publication. They also verify
  delivery and acknowledgement when the session stays current.
