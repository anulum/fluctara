<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Realtime space weather
-->

# Changed (2026-12-20 — realtime space weather)

- Separated space-weather collection and observation reporting from astronomical calculations.
  Existing imports from `fluctara.cosmic.realtime` continue to work. The live-feed switch,
  cache expiry and reporting of unavailable measurements are unchanged.
