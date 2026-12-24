<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Adaptive session stop
-->

# Fixed (2026-12-24 — Adaptive session stop)

- Stopping an adaptive session preserves its first summary and duration.
  Later starts, baseline changes, samples and simulator adjustments return
  HTTP 409. Create a new session to resume.
