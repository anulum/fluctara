<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — HealthKit time windows
-->

# Fixed (2026-12-24 — HealthKit time windows)

- Apple Watch sync now counts samples within the requested interval.
  Daily summaries use the UTC day of each reading, including those
  recorded across midnight in another time zone. Invalid heart rate
  and RR timestamps are refused before any sample in the batch is stored.
