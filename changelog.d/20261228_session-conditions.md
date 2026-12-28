<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Session telemetry and recorded conditions
-->

# Fixed (2026-12-28 — Session telemetry and recorded conditions)

- Protect stored session events from edits to tick results and history
  reads. Discard events and scores that arrive after their session ends,
  including when another session has already started.
- Keep the conditions recorded at the start intact through completion.
  Python sessions can also use a recorded space-weather observation.
