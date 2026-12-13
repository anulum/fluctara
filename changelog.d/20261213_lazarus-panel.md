<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Lazarus simulator controls
-->

# Fixed (2026-12-13 — Lazarus simulator controls)

- The Lazarus page now loads the server catalogue, starts the selected
  simulation and shows its current and final coherence. Refresh to recover
  after a connection loss. Steps send no biometric data.
- Unknown start fields such as `track_id` return HTTP 422 without replacing
  the current run. Send `target` with an identifier from `GET /api/v1/lazarus/targets`.
