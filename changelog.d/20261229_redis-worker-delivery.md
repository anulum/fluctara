<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Cross-worker delivery checks
-->

# Changed (2026-12-29 — Cross-worker delivery checks)

- Verify that an alert reaches the signed-in user once and that a room
  message reaches the host through the room's Redis channel.
- Check that the same group connection receives messages before and after
  Redis restarts, including one from a newly started worker.
