<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Shared SQLite updates
-->

# Fixed (2026-12-20 — competing updates)

- Competing SQLite updates now wait for a busy writer and reload the record
  before retrying. Repeated conflicts use the observed transaction time to
  pace retries within the existing attempt limit.
