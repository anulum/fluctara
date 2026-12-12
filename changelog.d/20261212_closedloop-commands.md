<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Closed-loop command delivery
-->

# Fixed (2026-12-12 — Closed-loop commands)

- Release account database connections when their worker exits, including
  after a WebSocket closes. Reuse the connection while the worker runs.
- Verify that malformed acknowledgements preserve the last accepted target,
  that a second socket can stop an adaptation before delivery and that a
  restarted demonstration rejects the earlier session's acknowledgement.
