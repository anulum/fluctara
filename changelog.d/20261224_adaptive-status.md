<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Adaptive session status
-->

# Fixed (2026-12-24 — Adaptive session status)

- `GET /api/v2/adaptive/status` now counts only the signed-in account's
  unfinished sessions. Calling `status_payload()` in Python without an owner
  counts only sessions created without an owner.
