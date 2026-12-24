<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — HealthKit sample batches
-->

# Fixed (2026-12-24 — HealthKit sample batches)

- A rejected heart rate or RR batch no longer leaves earlier samples
  in the daily summary or live session. Correcting and resending the
  batch therefore counts each reading once. Both views now use the same
  field when a sample contains several values, including zero.
