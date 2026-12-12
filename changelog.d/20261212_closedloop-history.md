<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Closed-loop history retention
-->

# Fixed (2026-12-12 — Closed-loop history retention)

- Rebinding a used coordinator no longer exposes the previous session’s
  history on an empty account. Editing a returned event leaves the stored
  record intact. Nonpositive Python history limits return no events.
- An integration test checks that the coordinator and a reopened SQLite
  mirror retain the same 200 most recent adaptations in order after
  repeated overflow.
