<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Notification inbox
-->

# Changed (2026-12-12 — Notification inbox)

- Count inbox states in the database and mark unread deliveries in one
  update. Preserve earlier read times on migrated messages. Support the
  documented `unread` filter alongside `delivered`.
- Validate alert conditions and metrics before writing a rule or starting
  a cooldown. Use finite JSON numbers for thresholds.
- Correct the account-scoped API paths, status filters and examples.
