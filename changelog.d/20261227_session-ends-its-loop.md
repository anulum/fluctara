<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — A session ends the loop that it started
-->

# Fixed (2026-12-27 — a session ends the loop that it started)

- Aborting a guided session stops the closed loop that the session started. The
  loop used to go on, and `/api/v1/closedloop/status` said that it was running.
- The cooldown and the abort of a session leave a closed loop alone that was
  started on its own while the session ran.
- A reading that is still being scored when a session is aborted no longer
  brings the session back.
