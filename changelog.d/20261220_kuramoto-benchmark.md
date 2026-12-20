<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Kuramoto benchmark coverage
-->

# Added (2026-12-20 — Kuramoto V2 benchmark)

- The new `compiled_kuramoto_v2_n20_4organ_pac_h2` benchmark adds
  phase-to-amplitude coupling from node 6 to node 2 and second-harmonic
  coupling from node 6 to node 1. Before timing, it checks each effect
  against a first-harmonic control with the same gain and delay.
- The original `compiled_kuramoto_v2_n20_4organ` benchmark retains its
  108 local connections for comparisons with previous runs.
