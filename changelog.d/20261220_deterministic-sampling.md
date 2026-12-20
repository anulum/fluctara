<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Deterministic sampling
-->

# Changed (2026-12-20 — deterministic sampling)

- Kuramoto V1, Kuramoto V2 and Tonnetz harmony now share one random number
  generator. Each engine keeps its existing seed handling and draw order so
  saved programs replay the same oscillator trajectories and audio samples.
- Corrected the four-organ Kuramoto benchmark to use the slow delay buffer
  only for the two low-frequency sources that meet its phase error limit.
