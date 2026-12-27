<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Offline HRV replay
-->

# Fixed (2026-12-27 — Offline HRV replay)

- Accept 20 detected beats (19 intervals) and report the correct number of
  beats for shorter recordings. A non-finite reading now always fails the
  range check.
