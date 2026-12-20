<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Probe routing
-->

# Changed (2026-12-20 — probe routing)

- The server matches `/live`, `/ready` and `/health` before scanning application
  routes. The probes retain their dependency checks and response formats.
- The closed-loop concurrency test checks that a health response arrives while
  another process holds the account lock. It records individual request times,
  event-loop delay, CPU time and full garbage collections.
